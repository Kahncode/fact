# Windows liveness from the process's own handle

**What:** `fact.core.process_records.process_alive(proc)` is fact's liveness check: a process is gone when psutil says it is not running, when it is a zombie, or, on Windows only, when its own handle is signalled (`_exited_on_windows`: `OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION)` then `WaitForSingleObject(handle, 0)` through `ctypes`; a pid Windows rejects as unknown has exited, one it will not open to us is taken as running; any `psutil.Error` is gone). `find_process`, `SelfRestart` (the launcher check of `fact dev` / `fact runner`) and `Child.exited` for an adopted child use it.

**Why:** psutil 7.2.2 on Windows counts a process as running while its pid is listed by `EnumProcesses`, which an exited process is while any handle to it is open, so `is_running()` and `pid_exists()` called a dead process alive at random and made `test_relaunch` and `test_supervisor` flake on `test-windows`.

**Choices:** the task asked for `proc.wait(timeout=0)` on Windows; psutil's `wait` polls the same pid listing, so it would not have seen the exit. Asking the kernel for the process's own handle does. Nothing waits on other platforms, where it would reap a child of ours whose `Popen` still reads its exit code.
