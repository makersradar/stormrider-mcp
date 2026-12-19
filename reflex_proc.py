"""stormrider-mcp processes — nothing stays behind when the program that started it is gone.

die_with_me(proc)      the child ends together with this process, however this one ends (also when its window is closed
                       or it is killed): a Windows job object with KILL_ON_JOB_CLOSE.
when_gone(pid, func)   call func once the process pid has ended.
"""

from __future__ import annotations

import os
import threading
from typing import Any, Callable

_JOB: Any = None
_LOCK = threading.Lock()


def _job():
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = ctypes.c_void_p
    job = k32.CreateJobObjectW(None, None)
    info = Extended()
    info.Basic.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not job or not k32.SetInformationJobObject(ctypes.c_void_p(job), 9, ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return job  # never closed: Windows closes it when this process ends, and that ends the children


def die_with_me(proc) -> bool:
    """Tie a subprocess.Popen to this process. Best effort: False if it could not be tied (it then ends normally)."""
    global _JOB
    if os.name != "nt":
        return False
    try:
        import ctypes
        with _LOCK:
            if _JOB is None:
                _JOB = _job()
        return bool(ctypes.WinDLL("kernel32").AssignProcessToJobObject(ctypes.c_void_p(_JOB),
                                                                       ctypes.c_void_p(int(proc._handle))))
    except Exception:
        return False


def when_gone(pid: int, func: Callable[[], None]) -> bool:
    """Watch a process in the background. False if it cannot be watched (func is then never called)."""
    if os.name != "nt" or not pid:
        return False
    import ctypes
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    handle = k32.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE; the open handle also pins the pid
    if not handle:
        return False

    def wait():
        k32.WaitForSingleObject(ctypes.c_void_p(handle), 0xFFFFFFFF)
        k32.CloseHandle(ctypes.c_void_p(handle))
        func()
    threading.Thread(target=wait, name="reflex-owner", daemon=True).start()
    return True
