"""Typing uses real key presses where the keyboard layout has the character, Unicode input otherwise."""
import sys

import pytest

import reflex_act as act

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows keyboard layouts")

SHIFT, ALTGR = 1, 6


def _loaded(lang):
    """Layouts already active on this PC; tests never load one, that would change the user's input settings."""
    import ctypes
    u = ctypes.WinDLL("user32")
    u.GetKeyboardLayoutList.argtypes = [ctypes.c_int, ctypes.c_void_p]
    arr = (ctypes.c_void_p * 32)()
    n = u.GetKeyboardLayoutList(32, arr)
    return next((int(h) for h in arr[:n] if h and (int(h) & 0xFFFF) == lang and ((int(h) >> 16) & 0xFFFF) == lang), None)


@pytest.fixture
def german():
    return _loaded(0x0407) or pytest.skip("no German layout on this PC")


@pytest.fixture
def sent(monkeypatch):
    log = []
    monkeypatch.setattr(act, "_send", lambda inp: log.append((inp.u.ki.wVk, inp.u.ki.wScan, inp.u.ki.dwFlags)) or True)
    monkeypatch.setattr(act.time, "sleep", lambda s: None)
    return log


def test_plain_shift_and_altgr_keys(german):
    assert act._char_key("2", german)[::2] == (ord("2"), 0)
    assert act._char_key(".", german)[2] == 0
    assert act._char_key("P", german)[::2] == (ord("P"), SHIFT)
    assert act._char_key("ü", german)[2] == 0
    assert act._char_key("@", german)[::2] == (ord("Q"), ALTGR)
    assert act._char_key("\\", german)[2] == ALTGR


def test_caps_lock_does_not_swap_the_case(german):
    assert act._char_key("a", german, caps=True)[2] == SHIFT
    assert act._char_key("A", german, caps=True)[2] == 0


@pytest.mark.parametrize("ch", ["^", "´", "`", "😀", "日", "\x03", "\x1b"])
def test_no_single_key_press(german, ch):
    assert act._char_key(ch, german) is None


def test_ime_or_unknown_layout_gets_unicode():
    assert act._char_key("a", 0x04110411) is None
    assert act._char_key("a", 0) is None


def test_mixed_text_and_released_modifiers(german, sent, monkeypatch):
    monkeypatch.setattr(act, "_foreground_layout", lambda: german)
    res = act.type_text("A@😀\n")
    assert res["chars"] == 4 and res["unicode_chars"] == 1
    down = [vk for vk, _s, f in sent if vk and not f & act.KEYEVENTF_KEYUP]
    up = [vk for vk, _s, f in sent if vk and f & act.KEYEVENTF_KEYUP]
    assert sorted(down) == sorted(up)
    assert down == [0x10, ord("A"), 0xA5, ord("Q"), 0x0D]
    assert len([1 for vk, _s, f in sent if not vk and f & act.KEYEVENTF_UNICODE]) == 4  # surrogate pair, down + up


class _FakeUser32:
    """Only what focus_window calls; records the order."""
    def __init__(self, front, iconic=False):
        self.front, self.iconic, self.shown = front, iconic, []

    def IsIconic(self, h): return self.iconic
    def ShowWindow(self, h, cmd): self.shown.append(cmd)
    def GetForegroundWindow(self): return self.front
    def GetWindowThreadProcessId(self, h, p): return 0
    def BringWindowToTop(self, h): return True
    def MapVirtualKeyW(self, vk, t): return 0

    def SetForegroundWindow(self, h):
        self.front = h.value
        return True


def test_focus_leaves_a_window_in_front_alone(sent, monkeypatch):
    fake = _FakeUser32(front=7)
    monkeypatch.setattr(act, "_user32", fake)
    assert act.focus_window(7)["ok"] and not sent and not fake.shown


def test_focus_never_taps_alt_alone_and_keeps_the_window_size(sent, monkeypatch):
    fake = _FakeUser32(front=3)
    monkeypatch.setattr(act, "_user32", fake)
    assert act.focus_window(7)["ok"] and not fake.shown
    assert [vk for vk, _s, _f in sent] == [0x12, 0xE8, 0xE8, 0x12]


def test_focus_restores_a_minimized_window(sent, monkeypatch):
    fake = _FakeUser32(front=3, iconic=True)
    monkeypatch.setattr(act, "_user32", fake)
    assert act.focus_window(7)["ok"] and fake.shown == [9]
