"""Fork a disposable, descriptor-free evaluator. No credentials in this service."""

from __future__ import annotations

import ctypes as c
import errno
import json
import os
import resource
import signal
import struct
import traceback
from pathlib import Path

from OCP.OSD import OSD_Parallel, OSD_ThreadPool

from .program import MAX_BREP, evaluate

LIBC = c.CDLL(None, use_errno=True)
SECCOMP = c.CDLL("libseccomp.so.2", use_errno=True)
SECCOMP.seccomp_init.argtypes = [c.c_uint32]
SECCOMP.seccomp_init.restype = c.c_void_p
SECCOMP.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
SECCOMP.seccomp_rule_add.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint]
SECCOMP.seccomp_load.argtypes = [c.c_void_p]
SECCOMP.seccomp_release.argtypes = [c.c_void_p]
# Linux seccomp defaults to EPERM. No open/openat, network, exec, clone/fork,
# shared memory, process signalling, ptrace, or filter administration.
ALLOWED = """
read write writev close fstat lseek brk mmap mprotect munmap mremap madvise
getpid gettid getuid geteuid getgid getegid clock_gettime gettimeofday time
rt_sigreturn rt_sigaction rt_sigprocmask sigaltstack futex sched_yield
sched_getaffinity getrandom restart_syscall exit exit_group
""".split()


class GeometryFailure(Exception):
    def __init__(self, message: str, params: dict | None = None, source: str | None = None):
        super().__init__(message)
        self.params = params
        self.source = source


def apply_filter():
    if LIBC.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        raise OSError("no_new_privs is required")
    ctx = SECCOMP.seccomp_init(0x00050000 | errno.EPERM)
    if not ctx:
        raise OSError("Cannot allocate seccomp context")
    try:
        for name in ALLOWED:
            number = SECCOMP.seccomp_syscall_resolve_name(name.encode())
            if number >= 0 and SECCOMP.seccomp_rule_add(ctx, 0x7FFF0000, number, 0):
                raise OSError("Cannot install seccomp rule")
        if SECCOMP.seccomp_load(ctx):
            raise OSError("Cannot enforce seccomp. Execution refused.")
    finally:
        SECCOMP.seccomp_release(ctx)


def limits(cpu: int, memory_mb: int, wall: int):
    # Limit incremental allocation, excluding preloaded shared OCCT/VTK libraries.
    baseline = int(Path("/proc/self/statm").read_text().split()[0]) * os.sysconf("SC_PAGE_SIZE")
    size = baseline + (memory_mb << 20)
    resource.setrlimit(resource.RLIMIT_AS, (size, size))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(wall)


def run_isolated(payload: dict) -> tuple[dict, bytes]:
    reader, writer = os.pipe()
    parent_id = os.getpid()
    pid = os.fork()
    if pid == 0:
        try:
            if LIBC.prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent_id:
                os._exit(72)
            os.close(reader)
            os.environ.clear()
            # Keep only the one-way response pipe. No inherited Unix socket or stdin.
            for name in os.listdir("/proc/self/fd"):
                fd = int(name)
                if fd != writer:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
            validated = {}
            try:
                limits(25, 1024, 40)
                OSD_Parallel.SetUseOcctThreads_s(True)
                OSD_ThreadPool.DefaultPool_s(1).SetNbDefaultThreadsToLaunch(1)
                apply_filter()
                info, data = evaluate(payload, validated)
            except BaseException:
                info = {"error": traceback.format_exc(limit=12)[-4200:], **validated}
                data = b""
            meta = json.dumps(info, ensure_ascii=False, allow_nan=False).encode()
            with os.fdopen(writer, "wb") as pipe:
                pipe.write(struct.pack("!I", len(meta)))
                pipe.write(meta)
                pipe.write(data)
            os._exit(0)
        except BaseException:
            os._exit(71)
    os.close(writer)
    try:
        with os.fdopen(reader, "rb") as pipe:
            raw = pipe.read(MAX_BREP + (180 << 10))
    finally:
        _, status = os.waitpid(pid, 0)
    if status or len(raw) < 4:
        exit_code = os.waitstatus_to_exitcode(status)
        raise GeometryFailure(
            f"OCCT evaluator exited ({exit_code}). Simplify geometry. Check kernel, resource limits and invalid operations."
        )
    offset = struct.unpack("!I", raw[:4])[0] + 4
    message = json.loads(raw[4:offset])
    if "error" in message:
        raise GeometryFailure(message["error"], message.get("params"), message.get("source"))
    if offset >= len(raw) or len(raw) - offset > MAX_BREP:
        raise GeometryFailure("Invalid evaluator response")
    return message, raw[offset:]
