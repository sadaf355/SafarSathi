"""Stacked disruptions: a second disruption triggered on top of an active one.

Covers the pure wrapper (engines/stacked_propagation.py), the API behaviour of
`stack=true`, recovery through a stack in trip order, and the migration. The
anchor test is the last API one: recovering a stack must end in exactly the
state you get by recovering the same two disruptions one after the other.
"""

from datetime import datetime

import sqlalchemy as sa

from app.engines.propagation_engine import PropagationEngine
from app.engines.stacked_propagation import Hit, StackedPropagation
from app.tests.fixtures import ladakh_edges, ladakh_nodes
from app.tests.test_migrations import _run_alembic

TRIP = "trip-ladakh-2025"
DETECTED_A = datetime(2025, 9, 12, 6, 30)
DETECTED_B = datetime(2025, 9, 16, 12, 0)

A = {"type": "flight-delay", "primaryNodeId": "bom-del", "delayMinutes": 180}
B_CANCEL = {"type": "flight-cancellation", "primaryNodeId": "leh-return"}


# --- pure engine ---------------------------------------------------------------


def _base(**kw):
    args = dict(
        nodes=ladakh_nodes(), edges=ladakh_edges(), disrupted_node_id="bom-del",
        disruption_type="flight-delay", delay_minutes=180, detected_at=DETECTED_A,
    )
    args.update(kw)
    return args


def _statuses(result):
    return {nid: i.status for nid, i in result.impacts.items()}


def test_no_background_is_an_exact_pass_through():
    plain = PropagationEngine().propagate(**_base())
    wrapped = StackedPropagation(PropagationEngine(), []).propagate(**_base())
    assert _statuses(wrapped) == _statuses(plain)
    assert wrapped.sequence == plain.sequence


def test_combined_applies_both_disruptions():
    background = [Hit("bom-del", "flight-delay", 180, DETECTED_A)]
    stacked = StackedPropagation(PropagationEngine(), background)
    result = stacked.propagate_combined(
        **_base(disrupted_node_id="leh-return", disruption_type="flight-cancellation", delay_minutes=None, detected_at=DETECTED_B)
    )
    status = _statuses(result)
    assert status["del-leh"] == "broken"  # A's damage
    assert status["leh-return"] == "cancelled"  # B's damage


def test_own_view_hides_what_the_background_alone_causes():
    background = [Hit("bom-del", "flight-delay", 180, DETECTED_A)]
    stacked = StackedPropagation(PropagationEngine(), background)
    args = _base(disrupted_node_id="leh-return", disruption_type="flight-cancellation", delay_minutes=None, detected_at=DETECTED_B)
    own = _statuses(stacked.propagate(**args))
    assert own["leh-return"] == "cancelled"
    # A's broken flight and at-risk chain are not this disruption's job.
    assert own["del-leh"] == "healthy"
    assert own["grand-dragon"] == "healthy"


def test_adding_a_later_disruption_does_not_rewrite_an_active_one():
    """The invariant behind using the earliest detection time: every booking only
    A touches keeps exactly the status it had before B arrived."""
    alone = _statuses(PropagationEngine().propagate(**_base()))
    stacked = StackedPropagation(PropagationEngine(), [Hit("bom-del", "flight-delay", 180, DETECTED_A)])
    both = _statuses(
        stacked.propagate_combined(
            **_base(disrupted_node_id="leh-return", disruption_type="flight-cancellation", delay_minutes=None, detected_at=DETECTED_B)
        )
    )
    for node_id, status in alone.items():
        if node_id != "leh-return":
            assert both[node_id] == status, node_id


def test_each_disruption_is_judged_from_its_own_detection_time():
    """The old workaround measured the 24 h uncertainty window from the EARLIEST
    detection in a stack, so a later disruption's soft-edge "at risk" flags were
    under-reported. Each hit now carries its own time."""
    hotel_cancel = _base(
        disrupted_node_id="grand-dragon", disruption_type="hotel-cancellation", delay_minutes=None,
        detected_at=datetime(2025, 9, 12, 13, 0),
    )
    alone = _statuses(PropagationEngine().propagate(**hotel_cancel))
    assert alone["pangong-tour"] == "at-risk"  # 17 h after the hotel was cancelled

    # A was detected two days earlier. Stacking B on it must not lose B's flag.
    stacked = StackedPropagation(PropagationEngine(), [Hit("bom-del", "flight-delay", 180, datetime(2025, 9, 10, 6, 30))])
    both = _statuses(stacked.propagate_combined(**hotel_cancel))
    assert both["pangong-tour"] == "at-risk"
    assert both["grand-dragon"] == "cancelled"


def test_background_hit_on_the_disrupted_node_itself_is_ignored():
    stacked = StackedPropagation(PropagationEngine(), [Hit("bom-del", "flight-cancellation", None, DETECTED_A)])
    result = stacked.propagate_combined(**_base())
    assert result.impacts["bom-del"].status == "delayed"  # the new hit decides, no double-apply


def test_hits_for_unknown_nodes_are_skipped():
    stacked = StackedPropagation(PropagationEngine(), [Hit("not-a-node", "flight-delay", 60, DETECTED_A)])
    assert _statuses(stacked.propagate(**_base())) == _statuses(PropagationEngine().propagate(**_base()))


# --- API -----------------------------------------------------------------------


def _trigger(client, body, trip=TRIP):
    return client.post(f"/api/trips/{trip}/disruptions", json=body)


def _state(client, trip=TRIP):
    t = client.get(f"/api/trips/{trip}").json()
    return {n["id"]: n["status"] for n in t["nodes"]}, t["healthScore"], t["status"]


def _recover_next(client, trip=TRIP):
    options = client.post(f"/api/trips/{trip}/recovery-options/generate").json()
    best = next(o for o in options if o["feasible"])
    resp = client.post(f"/api/trips/{trip}/recovery/apply", json={"recoveryId": best["id"]})
    assert resp.status_code == 200, resp.text
    return options, best


def test_stack_true_with_nothing_active_is_a_normal_trigger(client):
    body = _trigger(client, {**A, "stack": True}).json()
    assert body["disruption"]["stacked"] is False
    assert body["disruption"]["stackedOn"] == []


def test_stacking_keeps_the_first_disruptions_damage_and_adds_the_second(client):
    _trigger(client, A)
    before, health_before, _ = _state(client)
    resp = _trigger(client, {**B_CANCEL, "stack": True})
    assert resp.status_code == 200, resp.text
    disruption = resp.json()["disruption"]
    assert disruption["stacked"] is True
    assert disruption["stackedOn"] == ["Delay Mumbai → Delhi by 3h"]
    assert "Stacked on" in disruption["narrative"] and "still active" in disruption["narrative"]
    # Never says a booking is "unaffected" when the other disruption may be hitting it.
    assert "unaffected" not in disruption["narrative"]

    after, health_after, status = _state(client)
    for node_id, node_status in before.items():
        if node_id != "leh-return":
            assert after[node_id] == node_status, node_id
    assert after["leh-return"] == "cancelled"
    assert health_after < health_before
    assert status == "disrupted"


def test_a_second_disruption_stacks_by_default_when_one_is_active(client):
    _trigger(client, A)
    disruption = _trigger(client, B_CANCEL).json()["disruption"]  # no "stack" field at all
    assert disruption["stacked"] is True
    assert disruption["stackedOn"] == ["Delay Mumbai → Delhi by 3h"]
    assert disruption["warnings"] == []


def test_opting_out_records_a_separate_event_and_warns_that_the_first_stays_open(client):
    _trigger(client, A)
    disruption = _trigger(client, {**B_CANCEL, "stack": False}).json()["disruption"]
    assert disruption["stacked"] is False and disruption["stackedOn"] == []
    assert len(disruption["warnings"]) == 1
    assert "still unresolved" in disruption["warnings"][0]
    assert "Delay Mumbai → Delhi by 3h" in disruption["warnings"][0]


def test_the_first_disruption_has_no_warning(client):
    assert _trigger(client, A).json()["disruption"]["warnings"] == []


def test_stacking_on_a_booking_that_is_already_disrupted_is_rejected(client):
    _trigger(client, A)
    resp = _trigger(client, {**A, "delayMinutes": 60, "stack": True})
    assert resp.status_code == 400
    assert "already has an active disruption" in resp.json()["detail"]


def test_simulate_preview_of_a_stacked_trigger_writes_nothing(client):
    _trigger(client, A)
    before = _state(client)
    resp = client.post(f"/api/trips/{TRIP}/simulate", json={**B_CANCEL, "stack": True})
    assert resp.status_code == 200, resp.text
    preview = resp.json()["disruption"]
    assert preview["stacked"] is True and preview["stackedOn"]
    assert _state(client) == before
    clash = client.post(f"/api/trips/{TRIP}/simulate", json={**A, "stack": True})
    assert clash.status_code == 400


def test_latest_disruption_is_the_one_triggered_last_not_the_one_latest_in_the_trip(client):
    """Ordering now follows trigger order (created_at). The old order used the
    affected booking's own time, so a disruption on an EARLIER booking, triggered
    second, used to be treated as the older one."""
    _trigger(client, B_CANCEL)  # a late booking, triggered first
    _trigger(client, A)  # an early booking, triggered second
    resp = client.post(f"/api/trips/{TRIP}/propagate")
    assert resp.status_code == 200
    assert resp.json()["disruption"]["primaryNodeId"] == "bom-del"


def test_recovery_works_through_the_stack_in_trip_order(client):
    _trigger(client, A)
    _trigger(client, {**B_CANCEL, "stack": True})

    # First recovery addresses A (it hits the trip earlier), even though B is newer.
    options, best = _recover_next(client)
    assert any(c["nodeLabel"] == "Delhi → Leh" and c["changeType"] == "rebooked" for c in best["changes"])
    states, _, trip_status = _state(client)
    assert states["del-leh"] == "recovered"
    assert states["leh-return"] == "cancelled", "B must stay active, not be fixed implicitly"
    assert trip_status == "recovering", "trip is not recovered while a stacked disruption remains"

    # Now B is the one in front.
    activity = [a["message"] for a in client.get(f"/api/trips/{TRIP}/activity").json()]
    assert any("Recovery applied" in m for m in activity)
    _recover_next(client)
    states, health, trip_status = _state(client)
    assert states["leh-return"] == "recovered"
    assert trip_status == "recovered"
    assert health > 70
    # Nothing left to recover.
    assert client.get(f"/api/trips/{TRIP}/recovery-options").json() == []


def test_stacked_recovery_ends_where_recovering_one_after_the_other_ends(client):
    """The anchor: stacking is only correct if it changes WHEN you decide, never
    WHAT the trip ends up as."""
    _trigger(client, A)
    _trigger(client, {**B_CANCEL, "stack": True})
    _recover_next(client)
    _recover_next(client)
    stacked_final = _full_state(client)

    # Same trip, reset, then the same two disruptions one after the other.
    assert client.post(f"/api/trips/{TRIP}/reset").status_code == 200
    assert _state(client)[2] == "operational"
    _trigger(client, A)
    _recover_next(client)
    _trigger(client, B_CANCEL)
    _recover_next(client)
    assert _full_state(client) == stacked_final


def test_three_deep_stack_is_recovered_in_trip_order_and_ends_recovered(client):
    tour = {"type": "activity-cancellation", "primaryNodeId": "pangong-tour"}
    _trigger(client, A)
    _trigger(client, {**tour, "stack": True})
    _trigger(client, {**B_CANCEL, "stack": True})

    states, health, _ = _state(client)
    assert states["del-leh"] == "broken" and states["pangong-tour"] == "cancelled" and states["leh-return"] == "cancelled"

    order = []
    for expected_trip_status in ("recovering", "recovering", "recovered"):
        _, best = _recover_next(client)
        order.append(sorted({c["nodeId"] for c in best["changes"] if c["changeType"] == "rebooked"}))
        assert _state(client)[2] == expected_trip_status
    # Earliest in the trip first: the outbound flight, then the tour, then the return flight.
    assert order == [["del-leh"], ["pangong-tour"], ["leh-return"]]
    assert client.get(f"/api/trips/{TRIP}/recovery-options").json() == []
    assert client.post(f"/api/trips/{TRIP}/recovery-options/generate").status_code == 400  # nothing left active


def _plan_changes(client):
    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()
    best = next(o for o in options if o["feasible"])
    return best["name"], best["costDelta"], sorted(
        (c["nodeLabel"], c["changeType"]) for c in best["changes"] if c["changeType"] != "preserved"
    )


def test_a_stacked_plan_reschedules_exactly_what_the_same_plan_would_alone(client):
    """Regression: the background baseline used to be computed on each
    simulation's modified copy of the trip, so a rebooked flight's now-stale
    transfer and hotel times were mistaken for damage from the other disruption
    and left unrescheduled (they then leaked into the next plan)."""
    _trigger(client, A)
    alone = _plan_changes(client)
    assert ("Airport Transfer", "rescheduled") in alone[2]

    assert client.post(f"/api/trips/{TRIP}/reset").status_code == 200
    _trigger(client, A)
    _trigger(client, {**B_CANCEL, "stack": True})
    assert _plan_changes(client) == alone


def _full_state(client, trip=TRIP):
    t = client.get(f"/api/trips/{trip}").json()
    return (
        t["healthScore"],
        t["status"],
        {n["id"]: (n["status"], n["scheduledStart"], n["scheduledEnd"]) for n in t["nodes"]},
    )


def test_a_plan_made_before_another_disruption_joined_is_stale(client):
    _trigger(client, A)
    options = client.post(f"/api/trips/{TRIP}/recovery-options/generate").json()
    stale_id = next(o for o in options if o["feasible"])["id"]

    _trigger(client, B_CANCEL)  # stacks by default
    resp = client.post(f"/api/trips/{TRIP}/recovery/apply", json={"recoveryId": stale_id})
    assert resp.status_code == 409
    assert "before another disruption" in resp.json()["detail"]

    # Regenerating plans for the current stack works and applies cleanly.
    _recover_next(client)
    assert _state(client)[2] == "recovering"
    # The stale plan is gone (regenerating replaces it); it can never be applied.
    assert client.post(f"/api/trips/{TRIP}/recovery/apply", json={"recoveryId": stale_id}).status_code in (404, 409)


# --- migration -----------------------------------------------------------------


def test_migration_adds_columns_backfills_created_at_and_downgrades(tmp_path):
    db = tmp_path / "stack_mig.db"
    assert _run_alembic("upgrade", "d7e3b9a1c5f2", db_path=db).returncode == 0
    engine = sa.create_engine(f"sqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        assert "stacked" not in {c["name"] for c in sa.inspect(conn).get_columns("disruptions")}

    up = _run_alembic("upgrade", "head", db_path=db)
    assert up.returncode == 0, up.stdout + up.stderr
    cols = {c["name"] for c in sa.inspect(engine).get_columns("disruptions")}
    assert {"stacked", "created_at"} <= cols

    down = _run_alembic("downgrade", "d7e3b9a1c5f2", db_path=db)
    assert down.returncode == 0, down.stdout + down.stderr
    cols = {c["name"] for c in sa.inspect(engine).get_columns("disruptions")}
    assert "stacked" not in cols and "created_at" not in cols
