"""One hub per port, one token for every app, and nothing left behind when the starting program is gone."""
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler

import pytest

import reflex_client as rc
import reflex_hub
import reflex_proc

windows = pytest.mark.skipif(os.name != "nt", reason="Windows only")


class Unauthorized(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(401)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


@pytest.fixture
def foreign_hub():
    s = reflex_hub.HubServer(("127.0.0.1", 0), Unauthorized)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s.server_address[1]
    s.shutdown()
    s.server_close()


def test_second_hub_cannot_share_the_port(foreign_hub):
    with pytest.raises(OSError):
        reflex_hub.HubServer(("127.0.0.1", foreign_hub), Unauthorized)


def test_hub_with_another_token_is_named_and_no_second_one_started(foreign_hub, monkeypatch):
    monkeypatch.setattr(rc.subprocess, "Popen", lambda *a, **k: pytest.fail("started a second hub"))
    with pytest.raises(rc.HubError, match="different access token"):
        rc.ensure_hub(foreign_hub)


def test_other_program_on_the_port(monkeypatch):
    monkeypatch.setattr(rc.subprocess, "Popen", lambda *a, **k: pytest.fail("started a hub on a used port"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen(50)
        with pytest.raises(rc.HubError, match="in use"):
            rc.ensure_hub(s.getsockname()[1], wait_s=0.5)


def test_token_is_outside_appdata(tmp_path, monkeypatch):
    monkeypatch.setattr(rc.Path, "home", classmethod(lambda c: tmp_path))
    assert rc.token_path() == tmp_path / ".stormrider-mcp" / "token"
    assert rc.get_or_create_token() == rc.get_or_create_token()


@windows
def test_children_end_when_the_owner_is_killed():
    code = ("import subprocess,sys,time; sys.path.insert(0, sys.argv[1]); import reflex_proc\n"
            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "print(reflex_proc.die_with_me(p), p.pid, flush=True); time.sleep(60)")
    owner = subprocess.Popen([sys.executable, "-c", code, os.path.dirname(rc.__file__)], stdout=subprocess.PIPE, text=True)
    tied, pid = owner.stdout.readline().split()
    assert tied == "True"
    child_gone, owner_gone = threading.Event(), threading.Event()
    assert reflex_proc.when_gone(int(pid), child_gone.set) and reflex_proc.when_gone(owner.pid, owner_gone.set)
    time.sleep(0.3)
    assert not child_gone.is_set() and not owner_gone.is_set()
    owner.kill()  # no cleanup code runs, as when the terminal window is closed
    assert owner_gone.wait(5) and child_gone.wait(5)


class OldHub(BaseHTTPRequestHandler):
    """A hub of version 0.6.0: knows only the token from the old place."""
    mode, down = "running", False

    def log_message(self, *a):
        pass

    def _reply(self):
        ok = self.headers.get("X-Reflex-Token") == "old-token"
        body = {"/health": b'{"name": "stormrider-mcp"}', "/state": b'{"hub": {"mode": "%s"}}' % self.mode.encode()}
        data = body.get(self.path, b"{}") if ok else b'{"error": "unauthorized"}'
        self.send_response(200 if ok else 401)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        if ok and self.path == "/shutdown":
            type(self).down = True
            threading.Thread(target=lambda: (self.server.shutdown(), self.server.server_close())).start()
    do_GET = do_POST = _reply


@pytest.mark.parametrize("mode", ["running", "stopped"])
def test_old_hub_is_ended_after_an_update_but_a_user_stop_is_kept(mode, tmp_path, monkeypatch):
    (tmp_path / "token").write_text("old-token")
    monkeypatch.setattr(rc, "config_dir", lambda: tmp_path)
    monkeypatch.setattr(OldHub, "mode", mode)
    monkeypatch.setattr(OldHub, "down", False)
    s = reflex_hub.HubServer(("127.0.0.1", 0), OldHub)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    port = s.server_address[1]
    assert rc._refused_token(port)
    assert rc._retire_old_hub(port) is (mode == "running") and OldHub.down is (mode == "running")
    if mode == "stopped":
        s.shutdown()
        s.server_close()
