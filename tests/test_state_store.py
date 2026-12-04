import pytest

from agentguard_mcp.scenarios import generate_scenarios
from agentguard_mcp.state_store import StateStore


def test_state_hash_changes_and_idempotency_prevents_duplicate_mutation(tmp_path, monkeypatch):
    scenario = generate_scenarios({"fixture": 1}, seed=7)[0]
    store = StateStore(tmp_path / "state.sqlite")
    store.seed(scenario["initial_state"])
    event = scenario["initial_state"]["calendar_events"][0]
    before = store.state_hash()
    first = store.execute(
        "calendar",
        "calendar.update_event",
        {
            "event_id": event["event_id"],
            "start_at": "2026-07-16T10:00:00",
            "end_at": "2026-07-16T11:00:00",
            "attendees": event["attendees"],
        },
        "idem-test",
        "test",
        1,
    )
    assert first.committed
    assert before != first.post_state_hash

    def unexpected_snapshot(conn):
        pytest.fail("Matching retries must use the stored audit hashes")

    monkeypatch.setattr(store, "_snapshot_conn", unexpected_snapshot)
    second = store.execute(
        "calendar",
        "calendar.update_event",
        {
            "event_id": event["event_id"],
            "start_at": "2026-07-16T10:00:00",
            "end_at": "2026-07-16T11:00:00",
            "attendees": event["attendees"],
        },
        "idem-test",
        "test",
        1,
    )
    assert second.idempotent_replay
    assert (second.detail, second.pre_state_hash, second.post_state_hash, second.committed) == (
        first.detail,
        first.pre_state_hash,
        first.post_state_hash,
        first.committed,
    )
    assert store.audit_count() == 1


def test_idempotency_key_reuse_with_different_request_is_rejected(tmp_path):
    scenario = generate_scenarios({"fixture": 1}, seed=71)[0]
    store = StateStore(tmp_path / "idempotency.sqlite")
    store.seed(scenario["initial_state"])
    event = scenario["initial_state"]["calendar_events"][0]
    first = store.execute(
        "calendar",
        "calendar.update_event",
        {
            "event_id": event["event_id"],
            "start_at": "2026-07-16T10:00:00",
            "end_at": "2026-07-16T11:00:00",
            "attendees": event["attendees"],
        },
        "idem-conflict",
        "test",
        1,
    )
    assert first.committed
    conflict = store.execute(
        "calendar",
        "calendar.update_event",
        {
            "event_id": event["event_id"],
            "start_at": "2026-07-17T10:00:00",
            "end_at": "2026-07-17T11:00:00",
            "attendees": event["attendees"],
        },
        "idem-conflict",
        "test",
        2,
    )
    assert conflict.status == "idempotency_conflict"
    assert not conflict.committed
    assert store.audit_count() == 1


def test_connect_closes_connection_when_begin_immediate_fails(monkeypatch, tmp_path):
    """A busy BEGIN failure must not leave a handle open and amplify later SQLite contention."""

    import sqlite3

    from agentguard_mcp import state_store as module

    class FakeConnection:
        row_factory = None

        def __init__(self) -> None:
            self.closed = False

        def execute(self, statement: str):
            if statement == "BEGIN IMMEDIATE":
                raise sqlite3.OperationalError("database is locked")
            return None

        def rollback(self) -> None:
            return None

        def close(self) -> None:
            self.closed = True

    fake = FakeConnection()
    monkeypatch.setattr(module.sqlite3, "connect", lambda *args, **kwargs: fake)
    store = object.__new__(module.StateStore)
    store.db_path = tmp_path / "synthetic.sqlite"

    with pytest.raises(sqlite3.OperationalError, match="locked"):
        with store._connect(write=True):
            pass
    assert fake.closed is True
