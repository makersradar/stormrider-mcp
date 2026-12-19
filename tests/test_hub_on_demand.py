"""A hub that a program started by the way ends when nobody needs it; the user's own hub and the user's stop stay."""
import threading
import time

import pytest

import reflex_hub
import reflex_proc


@pytest.fixture
def hub(monkeypatch):
    h = reflex_hub.Hub.__new__(reflex_hub.Hub)
    h.lock, h.mode, h.confirms, h.talk_pid, h._status, h._acted = threading.RLock(), "running", {}, 0, {}, 0.0
    h.on_demand, h.last_use, h._clients, h._unknown_client = True, time.time(), set(), False
    h.ends = {}
    monkeypatch.setattr(reflex_proc, "when_gone", lambda pid, f: h.ends.__setitem__(pid, f) is None)
    return h


def test_ends_after_its_programs_closed(hub):
    hub.used("/act", "11")
    hub.used("/tree", "12")
    hub.last_use -= 100
    assert hub.needed()  # both still open
    hub.ends[11]()
    assert hub.needed()
    hub.ends[12]()
    assert not hub.needed()


def test_ends_after_15_minutes_although_the_program_is_open(hub):
    hub.used("/act", "11")
    hub.last_use -= 901
    assert not hub.needed()


def test_watching_is_not_using(hub):
    hub.last_use -= 901
    hub.used("/status", "widget")
    hub.used("/health", "11")
    assert not hub.needed() and not hub.ends


def test_a_script_without_a_known_process_counts_by_time(hub):
    hub.used("/act", "")
    hub.last_use -= 100
    assert hub.needed()
    hub.last_use -= 900
    assert not hub.needed()


@pytest.mark.parametrize("change", [dict(on_demand=False), dict(mode="stopped"), dict(talk_pid=5), dict(confirms={"c1": {}}),
                                    dict(_status={"agent": {"kind": "thinking", "ts": time.time() + 60}})])
def test_stays_for_the_user_and_for_running_work(hub, change):
    hub.last_use -= 99999
    assert not hub.needed()
    vars(hub).update(change)
    assert hub.needed()


def test_requests_count_as_use(hub, monkeypatch):
    import reflex_client
    monkeypatch.setattr(reflex_client, "get_or_create_token", lambda: "t" * 32)
    monkeypatch.setattr(reflex_hub, "TOKEN", "t" * 32)
    hub.control = lambda *a, **k: {"ok": True}
    server = reflex_hub.HubServer(("127.0.0.1", 0), reflex_hub.make_handler(hub))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        hub.last_use = 0
        reflex_client._json("POST", "/control", port=server.server_port, body={"action": "status"})
        assert hub._clients == {reflex_client.CLIENT} and hub.last_use > 0
    finally:
        server.shutdown()
        server.server_close()
