"""
A Windows job object that kills the process put in it, and every process it starts, once its last handle closes.

The handle is not inheritable, so only this process holds it: however this process ends (returning, killed, its
console closed), Windows closes the handle and kills the job's processes. Processes the child started before it was
assigned are not in the job; `fact.cli.web_dev` kills its tree on a normal exit for those.
"""

import ctypes
from ctypes import wintypes

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_LIMIT_BREAKAWAY_OK = 0x0800
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9  # the JOBOBJECTINFOCLASS value
PROCESS_SET_QUOTA = 0x0100
PROCESS_TERMINATE = 0x0001


class _IoCounters(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_ulonglong)
        for name in ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")
    ]


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("per_process_user_time_limit", ctypes.c_int64),
        ("per_job_user_time_limit", ctypes.c_int64),
        ("limit_flags", wintypes.DWORD),
        ("minimum_working_set_size", ctypes.c_size_t),
        ("maximum_working_set_size", ctypes.c_size_t),
        ("active_process_limit", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority_class", wintypes.DWORD),
        ("scheduling_class", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicLimits),
        ("io", _IoCounters),
        ("process_memory_limit", ctypes.c_size_t),
        ("job_memory_limit", ctypes.c_size_t),
        ("peak_process_memory_used", ctypes.c_size_t),
        ("peak_job_memory_used", ctypes.c_size_t),
    ]


def _kernel32() -> ctypes.WinDLL:  # ty: ignore[missing-attribute] - Windows only
    k = ctypes.WinDLL("kernel32", use_last_error=True)  # ty: ignore[missing-attribute] - Windows only
    k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    k.SetInformationJobObject.restype = wintypes.BOOL
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.AssignProcessToJobObject.restype = wintypes.BOOL
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    return k


def _check(ok: object) -> None:
    if not ok:
        raise ctypes.WinError(ctypes.get_last_error())  # ty: ignore[missing-attribute] - Windows only


class KillOnClose:
    """
    Put process `pid` in a new kill-on-close job; `close` (or this process ending) kills what the job holds.

    With `breakaway`, a process started with `CREATE_BREAKAWAY_FROM_JOB` leaves the job instead of being refused.
    """

    def __init__(self, pid: int, *, breakaway: bool = False) -> None:
        self._k = _kernel32()
        self._job = self._k.CreateJobObjectW(None, None)
        _check(self._job)
        try:
            limits = _ExtendedLimits()
            limits.basic.limit_flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if breakaway:
                limits.basic.limit_flags |= JOB_OBJECT_LIMIT_BREAKAWAY_OK
            size = ctypes.sizeof(limits)
            _check(
                self._k.SetInformationJobObject(
                    self._job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), size
                )
            )
            process = self._k.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, pid)  # noqa: FBT003
            _check(process)
            try:
                _check(self._k.AssignProcessToJobObject(self._job, process))
            finally:
                self._k.CloseHandle(process)
        except OSError:
            self.close()
            raise

    def close(self) -> None:
        if self._job:
            self._k.CloseHandle(self._job)
            self._job = None
