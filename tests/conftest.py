"""Tests run without a desktop, a hub, models or a GPU: everything that touches the screen is faked."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
