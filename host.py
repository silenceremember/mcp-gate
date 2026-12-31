"""One local Windows process owns the independent stdio streams for this installation."""

import _winapi
import ctypes
import json
import msvcrt
import os
import shutil
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from gate import Lease, atomic, auto_election, encode, readjson, run, valid

STATE = ROOT / "state"
INFO = STATE / "host.json"
START, LIVE = 3, 4
PREFIX = r"\\.\pipe\mcp-gate-"
GRACE = 3


def attach(name, command):
    """Serialize startup with shutdown. Only return after the host owns both streams."""
    # Resolve relative commands and PATH in the launching client, never in the
    # shared process (which may have been started from a different project).
    if not os.path.isabs(command[0]):
        resolved = shutil.which(command[0])
        if resolved:
            command[0] = os.path.abspath(resolved)
        elif os.path.dirname(command[0]):
            command[0] = os.path.abspath(command[0])
        elif command[0].lower() in {"python", "python.exe", "pythonw", "pythonw.exe"}:
            command[0] = os.path.join(os.getcwd(), command[0])
    STATE.mkdir(exist_ok=True)
    guard = Lease(ROOT)
    deadline = time.monotonic() + 15
    while not guard.lock(START):
        if time.monotonic() >= deadline:
            raise TimeoutError("Gate host startup is busy")
        time.sleep(0.02)
    try:
        if guard.lock(LIVE):
            guard.unlock(LIVE)
            INFO.unlink(missing_ok=True)
            child = subprocess.Popen(
                [sys.executable, "-I", "-S", "-B", str(ROOT / "host.py")],
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            while not INFO.exists():
                if child.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("Gate host failed to start")
                time.sleep(0.02)
        info = readjson(INFO)
        handles = [msvcrt.get_osfhandle(i) for i in (0, 1, 2)]
        with Client(
            PREFIX + info["pipe"], family="AF_PIPE", authkey=bytes.fromhex(info["key"])
        ) as conn:
            conn.send_bytes(
                encode([name, command, os.getcwd(), dict(os.environ), handles])
            )
            if not conn.poll(5) or conn.recv_bytes(16) != b"ready":
                raise RuntimeError("Gate host could not accept this connection")
    finally:
        guard.unlock(START)


def streams(conn, handles, stack):
    # Use the OS-verified peer PID. Never accept a process ID from the message.
    pid = ctypes.c_ulong()
    if not ctypes.windll.kernel32.GetNamedPipeClientProcessId(
        ctypes.c_void_p(conn.fileno()), ctypes.byref(pid)
    ):
        raise ctypes.WinError()
    peer = _winapi.OpenProcess(_winapi.PROCESS_DUP_HANDLE, False, pid.value)
    result = []
    try:
        for handle, mode in zip(handles, ("rb", "wb", "wb"), strict=True):
            copy = _winapi.DuplicateHandle(
                peer,
                handle,
                _winapi.GetCurrentProcess(),
                0,
                False,
                _winapi.DUPLICATE_SAME_ACCESS,
            )
            flags = os.O_BINARY | (os.O_RDONLY if mode == "rb" else os.O_WRONLY)
            try:
                fd = msvcrt.open_osfhandle(copy, flags)
            except OSError:
                _winapi.CloseHandle(copy)
                raise
            result.append(stack.enter_context(os.fdopen(fd, mode)))
    finally:
        _winapi.CloseHandle(peer)
    return result


class Sessions:
    def __init__(self):
        self.lock = threading.Lock()
        self.count = 0
        self.last = time.monotonic()

    def idle(self):
        with self.lock:
            return self.count == 0 and time.monotonic() - self.last >= GRACE

    def status(self):
        with self.lock:
            return encode({"pid": os.getpid(), "connections": self.count})

    def serve(self, stack, params):
        try:
            with stack:
                run(*params)
        finally:
            with self.lock:
                self.count -= 1
                self.last = time.monotonic()

    def accept(self, listener):
        while True:
            try:
                with listener.accept() as conn, ExitStack() as stack:
                    if not conn.poll(5):
                        continue
                    data = conn.recv_bytes(4 * 1024 * 1024)
                    if data == b"status":
                        conn.send_bytes(self.status())
                        continue
                    name, cmd, cwd, env, handles = json.loads(data)
                    params = (
                        valid(name),
                        cmd,
                        *streams(conn, handles, stack),
                        cwd,
                        env,
                    )
                    with self.lock:
                        self.count += 1
                    threading.Thread(
                        target=self.serve, args=(stack.pop_all(), params), daemon=True
                    ).start()
                    conn.send_bytes(b"ready")
            except (AuthenticationError, EOFError, OSError, TypeError, ValueError):
                continue


def status():
    info = readjson(INFO)
    if not info:
        return None
    try:
        with Client(
            PREFIX + info["pipe"], family="AF_PIPE", authkey=bytes.fromhex(info["key"])
        ) as conn:
            conn.send_bytes(b"status")
            if conn.poll(1):
                return json.loads(conn.recv_bytes(256))
    except (AuthenticationError, EOFError, OSError, ValueError, KeyError):
        return None
    return None


def main():
    guard = Lease(ROOT)
    if not guard.lock(LIVE):
        return
    sessions = Sessions()
    key = os.urandom(32)
    address = os.urandom(16).hex()
    with Listener(PREFIX + address, family="AF_PIPE", authkey=key) as listener:
        threading.Thread(target=sessions.accept, args=(listener,), daemon=True).start()
        threading.Thread(target=auto_election, daemon=True).start()
        atomic(INFO, encode({"pid": os.getpid(), "pipe": address, "key": key.hex()}))
        while True:
            time.sleep(0.5)
            if sessions.idle() and guard.lock(START):
                if sessions.idle():
                    INFO.unlink(missing_ok=True)
                    # Keep both locks through process exit. A new launcher cannot
                    # attach while the final session is being retired.
                    return
                guard.unlock(START)


if __name__ == "__main__":
    main()
