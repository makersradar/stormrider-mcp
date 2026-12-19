"""Tests run without a desktop, a hub, models or a GPU: everything that touches the screen is faked."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def no_status_to_a_running_hub(monkeypatch):
    import reflex_client
    monkeypatch.setattr(reflex_client, "_send_status", lambda body: None)
