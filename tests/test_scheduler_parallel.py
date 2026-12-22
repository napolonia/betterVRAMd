"""Regression tests for same-model parallel scheduler admission."""

import pytest

from vramd.core.config import VRAMdConfig
from vramd.core.scheduler import InferenceScheduler, RequestStatus


def test_scheduler_model_selection_policy_defaults_to_drain_active_and_accepts_fair():
    assert VRAMdConfig().scheduler_model_selection_policy == "drain_active"
    assert (
        VRAMdConfig(scheduler_model_selection_policy="fair").scheduler_model_selection_policy
        == "fair"
    )


def test_scheduler_detaches_opaque_context_source_from_request_snapshots():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "source snapshot"}],
        native_model_turn=True,
    )
    source_snapshot = {
        "schema_version": 1,
        "messages": [{"message_id": "db-message-1", "fingerprint": "a" * 64}],
        "dependencies": [],
    }
    scheduler_request = scheduler._requests[request.request_id]
    scheduler_request.conversation_id = "conversation-1"
    scheduler_request.context_source = source_snapshot
    provenance = ({
        "kind": "canonical_history",
        "message_id": "db-message-1",
        "position": 0,
        "selection_kind": "current_user",
        "source_fingerprint": "a" * 64,
        "role": "user",
    },)
    scheduler_request.context_provenance = provenance

    fetched = scheduler.get_request(request.request_id)
    fetched.context_source["messages"][0]["fingerprint"] = "b" * 64
    fetched.context_provenance[0]["source_fingerprint"] = "b" * 64
    listed = scheduler.list_requests()[0]
    listed.context_source["messages"][0]["fingerprint"] = "c" * 64
    listed.context_provenance[0]["source_fingerprint"] = "c" * 64
    claimed = scheduler.next_request()
    claimed.context_source["messages"][0]["fingerprint"] = "d" * 64
    claimed.context_provenance[0]["source_fingerprint"] = "d" * 64

    assert scheduler.get_request(request.request_id).context_source == source_snapshot
    assert scheduler.get_request(request.request_id).context_provenance == provenance
    assert scheduler_request.context_source == source_snapshot
    assert scheduler_request.context_provenance == provenance


def test_scheduler_claims_same_model_up_to_parallel_capacity_and_holds_other_models():
    scheduler = InferenceScheduler(
        VRAMdConfig(worker_max_parallel_requests=2)
    )
    first = scheduler.submit("alpha", "first")
    second = scheduler.submit("alpha", "second")
    other = scheduler.submit("beta", "other")

    claimed_first = scheduler.next_request(max_running=2)
    assert claimed_first.request_id == first.request_id
    assert claimed_first.status == RequestStatus.RUNNING

    claimed_second = scheduler.next_request(
        active_model="alpha",
        max_running=2,
    )
    assert claimed_second.request_id == second.request_id
    assert claimed_second.status == RequestStatus.RUNNING

    # Capacity is full, and a request for another model cannot displace
    # either active request.
    assert scheduler.next_request(
        active_model="alpha",
        max_running=2,
    ) is None
    assert scheduler.get_request(other.request_id).status == RequestStatus.QUEUED

    scheduler.complete(claimed_first.request_id)
    # The remaining active alpha request still pins model selection.
    assert scheduler.next_request(
        active_model="alpha",
        max_running=2,
    ) is None

    scheduler.complete(claimed_second.request_id)
    claimed_other = scheduler.next_request(max_running=2)
    assert claimed_other.request_id == other.request_id
    assert claimed_other.model_name == "beta"



def test_scheduler_queues_excess_same_model_requests_until_capacity_frees():
    scheduler = InferenceScheduler(
        VRAMdConfig(worker_max_parallel_requests=2)
    )
    first = scheduler.submit("alpha", "first")
    second = scheduler.submit("alpha", "second")
    third = scheduler.submit("alpha", "third")

    claimed_first = scheduler.next_request(max_running=2)
    claimed_second = scheduler.next_request(
        active_model="alpha",
        max_running=2,
    )
    assert {claimed_first.request_id, claimed_second.request_id} == {
        first.request_id,
        second.request_id,
    }
    assert scheduler.get_request(third.request_id).status == RequestStatus.QUEUED
    assert scheduler.next_request(active_model="alpha", max_running=2) is None

    scheduler.complete(claimed_first.request_id)
    claimed_third = scheduler.next_request(active_model="alpha", max_running=2)
    assert claimed_third.request_id == third.request_id
    assert claimed_third.status == RequestStatus.RUNNING



def test_scheduler_request_ids_use_distinct_process_namespaces(monkeypatch):
    from vramd.core.scheduler import InferenceScheduler

    prefixes = iter((0x12345678, 0x12345679))
    monkeypatch.setattr(
        "vramd.core.scheduler.secrets.randbits",
        lambda bits: next(prefixes),
    )
    config = VRAMdConfig(worker_max_parallel_requests=1)
    first_scheduler = InferenceScheduler(config)
    second_scheduler = InferenceScheduler(config)

    first = first_scheduler.submit("alpha", "first")
    second = second_scheduler.submit("alpha", "second")

    assert first.request_id == 0x12345678 << 20
    assert second.request_id == 0x12345679 << 20
    assert first.request_id != second.request_id
    assert first.request_id < 2**53
    assert second.request_id < 2**53


def test_scheduler_specific_request_claim_respects_active_model_and_capacity():
    scheduler = InferenceScheduler(
        VRAMdConfig(worker_max_parallel_requests=2)
    )
    first = scheduler.submit("alpha", "first")
    second = scheduler.submit("beta", "second")

    claimed = scheduler.next_request(request_id=first.request_id, max_running=2)
    assert claimed.request_id == first.request_id

    assert scheduler.next_request(
        request_id=second.request_id,
        active_model="alpha",
        max_running=2,
    ) is None

    assert scheduler.next_request(
        request_id=second.request_id,
        active_model="alpha",
        max_running=1,
    ) is None




def test_scheduler_drain_active_policy_replenishes_slots_until_model_queue_is_empty():
    scheduler = InferenceScheduler(
        VRAMdConfig(
            worker_max_parallel_requests=2,
            scheduler_model_selection_policy="drain_active",
        )
    )
    alpha = [scheduler.submit("alpha", f"alpha {index}") for index in range(4)]
    beta = scheduler.submit("beta", "beta")

    first = scheduler.next_request(max_running=2)
    second = scheduler.next_request(active_model="alpha", max_running=2)
    assert {first.request_id, second.request_id} == {
        alpha[0].request_id,
        alpha[1].request_id,
    }

    scheduler.complete(first.request_id)
    third = scheduler.next_request(active_model="alpha", max_running=2)
    assert third.request_id == alpha[2].request_id

    scheduler.complete(second.request_id)
    fourth = scheduler.next_request(active_model="alpha", max_running=2)
    assert fourth.request_id == alpha[3].request_id

    scheduler.complete(third.request_id)
    assert scheduler.next_request(active_model="alpha", max_running=2) is None
    scheduler.complete(fourth.request_id)

    next_model = scheduler.next_request(max_running=2)
    assert next_model.request_id == beta.request_id

def test_scheduler_yields_after_parallel_model_batch_to_prevent_starvation():
    scheduler = InferenceScheduler(
        VRAMdConfig(
            worker_max_parallel_requests=2,
            scheduler_model_selection_policy="fair",
        )
    )
    alpha_first = scheduler.submit("alpha", "alpha first")
    alpha_second = scheduler.submit("alpha", "alpha second")
    alpha_third = scheduler.submit("alpha", "alpha third")
    beta = scheduler.submit("beta", "beta")

    first = scheduler.next_request(max_running=2)
    second = scheduler.next_request(active_model="alpha", max_running=2)
    assert {first.request_id, second.request_id} == {
        alpha_first.request_id,
        alpha_second.request_id,
    }

    scheduler.complete(first.request_id)
    # Beta is waiting and the initial alpha capacity batch has been filled.
    # Do not keep replenishing alpha while another model waits.
    assert scheduler.next_request(
        active_model="alpha",
        max_running=2,
    ) is None

    scheduler.complete(second.request_id)
    next_model = scheduler.next_request(max_running=2)
    assert next_model.request_id == beta.request_id

    scheduler.complete(next_model.request_id)
    final_alpha = scheduler.next_request(max_running=2)
    assert final_alpha.request_id == alpha_third.request_id




def test_fair_scheduler_continues_active_model_when_no_other_model_waits():
    scheduler = InferenceScheduler(
        VRAMdConfig(
            worker_max_parallel_requests=2,
            scheduler_model_selection_policy="fair",
        )
    )
    alpha = [scheduler.submit("alpha", f"alpha {index}") for index in range(3)]

    first = scheduler.next_request(max_running=2)
    second = scheduler.next_request(active_model="alpha", max_running=2)
    scheduler.complete(first.request_id)

    third = scheduler.next_request(active_model="alpha", max_running=2)
    assert third.request_id == alpha[2].request_id


def test_fair_scheduler_yields_if_competing_model_arrives_between_batches():
    scheduler = InferenceScheduler(
        VRAMdConfig(
            worker_max_parallel_requests=2,
            scheduler_model_selection_policy="fair",
        )
    )
    alpha_first = scheduler.submit("alpha", "alpha first")
    alpha_second = scheduler.submit("alpha", "alpha second")

    claimed = scheduler.next_request(max_running=2)
    assert claimed.request_id == alpha_first.request_id
    scheduler.complete(claimed.request_id)

    # Alpha was the only waiting model at the previous batch boundary.
    # Beta arrives before the retained alpha model starts its next batch.
    beta = scheduler.submit("beta", "beta")
    assert scheduler.next_request(active_model="alpha", max_running=2) is None
    next_model = scheduler.next_request(max_running=2)
    assert next_model.request_id == beta.request_id
    assert scheduler.get_request(alpha_second.request_id).status == RequestStatus.QUEUED


def test_scheduler_preserves_priority_within_each_fair_model_turn():
    scheduler = InferenceScheduler(
        VRAMdConfig(
            worker_max_parallel_requests=2,
            scheduler_model_selection_policy="fair",
        )
    )
    alpha_urgent = scheduler.submit("alpha", "urgent", priority=10)
    alpha_normal = scheduler.submit("alpha", "normal", priority=1)
    beta_urgent = scheduler.submit("beta", "beta urgent", priority=9)
    beta_normal = scheduler.submit("beta", "beta normal", priority=2)

    first = scheduler.next_request(max_running=2)
    assert first.request_id == alpha_urgent.request_id

    # A higher-priority request for another model must not displace alpha
    # while its initial same-model batch is being filled.
    second = scheduler.next_request(active_model="alpha", max_running=2)
    assert second.request_id == alpha_normal.request_id

    scheduler.complete(first.request_id)
    scheduler.complete(second.request_id)

    # Once alpha drains, beta receives its fair turn and retains its own
    # priority ordering.
    third = scheduler.next_request(max_running=2)
    assert third.request_id == beta_urgent.request_id
    fourth = scheduler.next_request(active_model="beta", max_running=2)
    assert fourth.request_id == beta_normal.request_id

def test_scheduler_round_robins_three_waiting_models():
    scheduler = InferenceScheduler(
        VRAMdConfig(
            worker_max_parallel_requests=1,
            scheduler_model_selection_policy="fair",
        )
    )
    requests = {
        model: [
            scheduler.submit(model, f"{model} first"),
            scheduler.submit(model, f"{model} second"),
        ]
        for model in ("alpha", "beta", "gamma")
    }

    first = scheduler.next_request()
    assert first.request_id == requests["alpha"][0].request_id
    scheduler.complete(first.request_id)

    second = scheduler.next_request()
    assert second.request_id == requests["beta"][0].request_id
    scheduler.complete(second.request_id)

    third = scheduler.next_request()
    assert third.request_id == requests["gamma"][0].request_id
    scheduler.complete(third.request_id)

    next_alpha = scheduler.next_request()
    assert next_alpha.request_id == requests["alpha"][1].request_id



def test_scheduler_preserves_structured_tool_protocol_messages():
    scheduler = InferenceScheduler(VRAMdConfig(worker_max_parallel_requests=1))
    messages = [
        {"role": "user", "content": "Read the file."},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-read-1",
                "type": "function",
                "function": {
                    "name": "files.read",
                    "arguments": "{\"path\":\"notes.txt\"}",
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "call-read-1",
            "content": "{\"status\":\"completed\",\"result\":\"contents\"}",
        },
    ]

    request = scheduler.submit("alpha", messages=messages)
    messages[1]["tool_calls"][0]["function"]["name"] = "mutated.after.submit"

    assert request.messages == (
        ("user", "Read the file."),
        ("assistant", None),
        ("tool", "{\"status\":\"completed\",\"result\":\"contents\"}"),
    )
    assert request.structured_messages[1]["tool_calls"][0]["function"]["name"] == "files.read"
    assert request.structured_messages[2]["tool_call_id"] == "call-read-1"

    claimed = scheduler.next_request()
    assert claimed.structured_messages == request.structured_messages


def test_scheduler_owns_sleep_decision_after_logical_turn_completion():
    scheduler = InferenceScheduler(
        VRAMdConfig(scheduler_model_selection_policy="drain_active")
    )
    first = scheduler.submit("alpha", "first")
    scheduler.submit("alpha", "second")
    claimed = scheduler.next_request()
    assert claimed.request_id == first.request_id

    completed = scheduler.complete(claimed.request_id)
    assert completed.status == RequestStatus.COMPLETED
    assert scheduler.should_sleep_model("alpha") is False

    second = scheduler.next_request(active_model="alpha")
    scheduler.complete(second.request_id)
    assert scheduler.should_sleep_model("alpha") is True



def test_scheduler_sleep_decision_ignores_only_the_request_being_completed():
    scheduler = InferenceScheduler(VRAMdConfig())
    first = scheduler.submit("alpha", "first")
    second = scheduler.submit("alpha", "second")
    scheduler.next_request(max_running=2)
    scheduler.next_request(active_model="alpha", max_running=2)

    assert scheduler.should_sleep_model(
        "alpha",
        completing_request_id=first.request_id,
    ) is False

    scheduler.complete(second.request_id)
    assert scheduler.should_sleep_model(
        "alpha",
        completing_request_id=first.request_id,
    ) is True


def test_scheduler_sleep_decision_respects_fair_model_turns_and_running_work():
    scheduler = InferenceScheduler(
        VRAMdConfig(
            worker_max_parallel_requests=2,
            scheduler_model_selection_policy="fair",
        )
    )
    alpha_first = scheduler.submit("alpha", "alpha first")
    alpha_second = scheduler.submit("alpha", "alpha second")
    scheduler.submit("alpha", "alpha third")
    scheduler.submit("beta", "beta")
    first = scheduler.next_request(max_running=2)
    second = scheduler.next_request(active_model="alpha", max_running=2)

    scheduler.complete(first.request_id)
    assert scheduler.should_sleep_model("alpha") is False
    scheduler.complete(second.request_id)
    assert scheduler.should_sleep_model("alpha") is True

    assert alpha_first.request_id != alpha_second.request_id
    assert scheduler.should_sleep_model("alpha", model_turn_leased=True) is False



def test_scheduler_dispatches_claimed_request_to_registered_execution_owner():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit("alpha", "dispatch me")
    received = []

    result = scheduler.dispatch_next(
        lambda claimed: received.append(claimed) or "worker-result"
    )

    assert result == "worker-result"
    assert len(received) == 1
    assert received[0].request_id == request.request_id
    assert received[0].status == RequestStatus.RUNNING
    assert scheduler.get_request(request.request_id).status == RequestStatus.RUNNING


def test_scheduler_resolves_model_worker_before_dispatch_handoff():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit("alpha", "dispatch to selected Worker")
    worker = object()
    resolved = []
    dispatched = []

    result = scheduler.dispatch_next(
        lambda claimed, selected: dispatched.append((claimed, selected)) or "done",
        worker_resolver=lambda model_name: resolved.append(model_name) or worker,
    )

    assert result == "done"
    assert resolved == ["alpha"]
    assert len(dispatched) == 1
    assert dispatched[0][1] is worker
    assert dispatched[0][0].request_id == request.request_id
    assert dispatched[0][0].status == RequestStatus.RUNNING


def test_scheduler_requeues_claim_when_dispatch_callback_declines_handoff():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit("alpha", "retry dispatch")
    assert scheduler.dispatch_next(lambda _claimed: None) is None

    queued = scheduler.get_request(request.request_id)
    assert queued.status == RequestStatus.QUEUED
    assert queued.phase == "queued"
    assert queued.started_at is None

    reclaimed = scheduler.next_request()
    assert reclaimed.request_id == request.request_id
    assert reclaimed.status == RequestStatus.RUNNING



def test_scheduler_requires_terminal_worker_signal_before_native_turn_completion():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "finish the turn"}],
        native_model_turn=True,
    )
    claimed = scheduler.next_request()
    assert claimed.request_id == request.request_id

    response = {
        "turn_id": request.turn_id,
        "status": "completed",
        "message": {"role": "assistant", "content": "finished"},
    }
    try:
        scheduler.complete(request.request_id)
    except RuntimeError as exc:
        assert "before Worker completion is reported" in str(exc)
    else:
        raise AssertionError("Native turn completed without a Worker completion signal")

    completed_signal = scheduler.report_worker_turn_completed(
        request.request_id,
        request.turn_id,
        response,
    )
    assert completed_signal.worker_turn_completed is True

    completed = scheduler.complete(request.request_id, result="finished")
    assert completed.status == RequestStatus.COMPLETED
    assert completed.worker_turn_completed is True


def test_scheduler_rejects_intermediate_or_mismatched_worker_turn_signals():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "call a tool"}],
        native_model_turn=True,
    )
    scheduler.next_request()
    # A Tool call, an approval wait, and an executing Tool are all
    # intermediate states of this same logical Worker turn.
    for intermediate_status in (
        "waiting_for_tool",
        "awaiting_approval",
        "tool_executing",
    ):
        intermediate = {
            "turn_id": request.turn_id,
            "status": intermediate_status,
            "message": {"role": "assistant", "content": ""},
        }
        try:
            scheduler.report_worker_turn_completed(
                request.request_id, request.turn_id, intermediate
            )
        except RuntimeError as exc:
            assert "not reported a completed logical turn" in str(exc)
        else:
            raise AssertionError(
                f"Intermediate Worker state {intermediate_status!r} was accepted as completion"
            )
        assert scheduler.get_request(request.request_id).worker_turn_completed is False

    try:
        scheduler.complete(request.request_id)
    except RuntimeError as exc:
        assert "before Worker completion is reported" in str(exc)
    else:
        raise AssertionError("Scheduler completed a turn during a Tool/approval phase")

    final = {
        "turn_id": "another-turn",
        "status": "completed",
        "message": {"role": "assistant", "content": "finished"},
    }
    try:
        scheduler.report_worker_turn_completed(
            request.request_id, request.turn_id, final
        )
    except RuntimeError as exc:
        assert "does not match" in str(exc)
    else:
        raise AssertionError("Mismatched Worker turn ID was accepted")



def test_native_turn_completion_returns_scheduler_next_action():
    scheduler = InferenceScheduler(VRAMdConfig())
    first = scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "first"}],
        native_model_turn=True,
    )
    second = scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "second"}],
        native_model_turn=True,
    )
    scheduler.next_request()
    response = {
        "turn_id": first.turn_id,
        "status": "completed",
        "message": {"role": "assistant", "content": "done"},
    }
    scheduler.report_worker_turn_completed(first.request_id, first.turn_id, response)
    completed = scheduler.complete(first.request_id)
    assert completed.post_completion_action == "dispatch_next"
    assert scheduler.get_request(second.request_id).status == RequestStatus.QUEUED


def test_native_turn_completion_selects_sleep_or_keep_awake_from_queue_state():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "finish"}],
        native_model_turn=True,
    )
    scheduler.next_request()
    response = {
        "turn_id": request.turn_id,
        "status": "completed",
        "message": {"role": "assistant", "content": "done"},
    }
    scheduler.report_worker_turn_completed(request.request_id, request.turn_id, response)
    completed = scheduler.complete(request.request_id)
    assert completed.post_completion_action == "sleep"

    leased_scheduler = InferenceScheduler(VRAMdConfig())
    leased = leased_scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "finish while leased"}],
        native_model_turn=True,
    )
    leased_scheduler.next_request()
    leased_response = {
        "turn_id": leased.turn_id,
        "status": "completed",
        "message": {"role": "assistant", "content": "done"},
    }
    leased_scheduler.report_worker_turn_completed(
        leased.request_id, leased.turn_id, leased_response
    )
    leased_completed = leased_scheduler.complete(
        leased.request_id, model_turn_leased=True
    )
    assert leased_completed.post_completion_action == "keep_awake"



def test_native_turn_completion_sleeps_before_dispatch_when_fair_policy_switches_models():
    scheduler = InferenceScheduler(
        VRAMdConfig(scheduler_model_selection_policy="fair")
    )
    active = scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "active"}],
        native_model_turn=True,
    )
    scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "same model queued"}],
        native_model_turn=True,
    )
    scheduler.submit(
        "beta",
        messages=[{"role": "user", "content": "other model queued"}],
        native_model_turn=True,
    )
    scheduler.next_request()
    response = {
        "turn_id": active.turn_id,
        "status": "completed",
        "message": {"role": "assistant", "content": "done"},
    }
    scheduler.report_worker_turn_completed(active.request_id, active.turn_id, response)
    completed = scheduler.complete(active.request_id)
    assert completed.post_completion_action == "sleep_then_dispatch"


def test_scheduler_selects_post_completion_sleep_for_non_native_inference():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit("alpha", "ordinary inference")
    claimed = scheduler.next_request()
    assert claimed.request_id == request.request_id

    completed = scheduler.complete(request.request_id, result="answer")

    assert completed.status == RequestStatus.COMPLETED
    assert completed.post_completion_action == "sleep"


def test_scheduler_keeps_non_native_worker_awake_for_queued_same_model_work():
    scheduler = InferenceScheduler(VRAMdConfig())
    first = scheduler.submit("alpha", "first")
    second = scheduler.submit("alpha", "second")
    scheduler.next_request()

    completed = scheduler.complete(first.request_id)

    assert completed.post_completion_action == "dispatch_next"
    assert scheduler.get_request(second.request_id).status == RequestStatus.QUEUED



def test_scheduler_failure_sleep_waits_for_running_siblings_but_ignores_queued_work():
    scheduler = InferenceScheduler(VRAMdConfig(worker_max_parallel_requests=2))
    first = scheduler.submit("alpha", "first")
    sibling = scheduler.submit("alpha", "sibling")
    queued = scheduler.submit("alpha", "queued")
    claimed_first = scheduler.next_request(max_running=2)
    claimed_sibling = scheduler.next_request(active_model="alpha", max_running=2)

    assert claimed_first.request_id == first.request_id
    assert claimed_sibling.request_id == sibling.request_id
    assert scheduler.should_sleep_after_failure("alpha") is False

    scheduler.fail(first.request_id, "inference failed")
    assert scheduler.should_sleep_after_failure("alpha") is False

    scheduler.complete(sibling.request_id)
    assert scheduler.get_request(queued.request_id).status == RequestStatus.QUEUED
    assert scheduler.should_sleep_after_failure("alpha") is True


def test_scheduler_failure_sleep_respects_active_model_turn_lease():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit("alpha", "request")
    claimed = scheduler.next_request()
    assert claimed.request_id == request.request_id

    scheduler.fail(request.request_id, "inference failed")

    assert scheduler.should_sleep_after_failure("alpha", model_turn_leased=True) is False
    assert scheduler.should_sleep_after_failure("alpha") is True


def test_scheduler_rejects_completed_worker_response_that_still_contains_tool_calls():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit(
        "alpha",
        messages=[{"role": "user", "content": "call a tool"}],
        native_model_turn=True,
    )
    scheduler.next_request()
    tool_call_response = {
        "turn_id": request.turn_id,
        "status": "completed",
        "message": {
            "role": "assistant",
            "content": "",
            "tool_calls": [{
                "id": "call-1",
                "type": "function",
                "function": {"name": "lookup", "arguments": "{}"},
            }],
        },
    }

    try:
        scheduler.report_worker_turn_completed(
            request.request_id, request.turn_id, tool_call_response
        )
    except RuntimeError as exc:
        assert "not an intermediate Tool call" in str(exc)
    else:
        raise AssertionError("Worker Tool-call response was accepted as turn completion")

    assert scheduler.get_request(request.request_id).worker_turn_completed is False
    try:
        scheduler.complete(request.request_id)
    except RuntimeError as exc:
        assert "before Worker completion is reported" in str(exc)
    else:
        raise AssertionError("Scheduler completed a turn that still had a Tool call")


def test_scheduler_queues_bounded_summary_generation_as_non_native_tool_free_inference():
    scheduler = InferenceScheduler(VRAMdConfig())
    request = scheduler.submit(
        "alpha",
        messages=[
            {"role": "system", "content": "Summarize the supplied source."},
            {"role": "user", "content": "Original conversation source."},
        ],
        max_tokens=256,
        thinking=False,
        native_model_turn=False,
        summary_generation=True,
        summary_context_capacity=2048,
        summary_max_input_tokens=1792,
    )

    assert request.status == RequestStatus.QUEUED
    assert request.native_model_turn is False
    assert request.summary_generation is True
    assert request.summary_context_capacity == 2048
    assert request.summary_max_input_tokens == 1792
    assert request.tools == ()

    claimed = scheduler.next_request()
    assert claimed.request_id == request.request_id
    assert claimed.summary_generation is True
    assert claimed.native_model_turn is False


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        (
            {"native_model_turn": True},
            "Tool-free chat messages outside a native model turn",
        ),
        (
            {"tools": [{"type": "function"}]},
            "Tool-free chat messages outside a native model turn",
        ),
        (
            {"summary_context_capacity": None},
            "summary_context_capacity must be a positive integer",
        ),
        (
            {"summary_max_input_tokens": None},
            "summary_max_input_tokens must be a positive integer",
        ),
        (
            {"summary_context_capacity": 512, "summary_max_input_tokens": 400, "max_tokens": 256},
            "budgets exceed the slot context capacity",
        ),
    ],
)
def test_scheduler_rejects_invalid_summary_generation_contract(overrides, message):
    scheduler = InferenceScheduler(VRAMdConfig())
    options = {
        "max_tokens": 128,
        "thinking": False,
        "native_model_turn": False,
        "summary_generation": True,
        "summary_context_capacity": 1024,
        "summary_max_input_tokens": 896,
    }
    options.update(overrides)

    with pytest.raises(ValueError, match=message):
        scheduler.submit(
            "alpha",
            messages=[{"role": "user", "content": "source"}],
            **options,
        )


def test_scheduler_rejects_summary_budgets_without_summary_generation():
    scheduler = InferenceScheduler(VRAMdConfig())
    with pytest.raises(ValueError, match="valid only for summary-generation"):
        scheduler.submit(
            "alpha",
            messages=[{"role": "user", "content": "source"}],
            thinking=False,
            summary_context_capacity=1024,
            summary_max_input_tokens=896,
        )
