"""Ollama is started with Stormrider when it is installed but not running (no real Ollama started here)."""
import urllib.error

import reflex_vision as v

DEAD = "http://127.0.0.1:9"  # nothing listens on the discard port


def test_refused_detection():
    assert v._refused(urllib.error.URLError(ConnectionRefusedError(10061, "refused")))
    assert not v._refused(urllib.error.URLError(TimeoutError("timed out")))


def test_autostart_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("REFLEX_OLLAMA_AUTOSTART", "0")
    r = v.ensure_ollama(DEAD)
    assert not r["ok"] and "not reachable" in r["error"]


def test_remote_ollama_is_never_started(monkeypatch):
    monkeypatch.setattr(v, "ollama_up", lambda base, timeout=1.0: False)
    r = v.ensure_ollama("http://10.0.0.5:11434")
    assert not r["ok"] and "not reachable" in r["error"]


def test_missing_ollama_gives_install_hint(monkeypatch):
    monkeypatch.setattr(v, "ollama_up", lambda base, timeout=1.0: False)
    monkeypatch.setattr(v, "ollama_exe", lambda: None)
    r = v.ensure_ollama("http://127.0.0.1:11434")
    assert not r["ok"] and "ollama.com/download" in r["error"]


def test_running_ollama_is_left_alone(monkeypatch):
    monkeypatch.setattr(v, "ollama_up", lambda base, timeout=1.0: True)
    assert v.ensure_ollama() == {"ok": True, "started": False}
    v.stop_ollama()  # nothing was started: must not fail or touch anything
