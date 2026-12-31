"""MCP Gate. Windows / Python 3.11+. A bounded stdio launcher, no network listener."""

import json
import msvcrt
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MANAGED = (
    "initialize",
    "tools/list",
    "resources/list",
    "resources/templates/list",
    "prompts/list",
)


def valid(name):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,90}", name):
        raise ValueError("Use a simple MCP server name")
    if re.fullmatch(r"(?i)(con|nul|aux|prn|com[0-9]|lpt[0-9])", name):
        raise ValueError("Reserved device name")
    return name


def paths(name):
    d = os.path.join(HERE, "state", valid(name))
    os.makedirs(d, exist_ok=True)
    return d


def atomic(path, data):
    tmp = os.fspath(path) + "." + str(os.getpid()) + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    for i in range(10):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 9:
                raise
            time.sleep(0.02)


def readjson(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def send(obj):
    sys.stdout.buffer.write(encode(obj) + b"\n")
    sys.stdout.buffer.flush()


def answer(req, result):
    send({"jsonrpc": "2.0", "id": req["id"], "result": result})


def error(req, text, code=-32000):
    if "id" in req:
        send(
            {
                "jsonrpc": "2.0",
                "id": req["id"],
                "error": {"code": code, "message": text},
            }
        )


# Two independent byte ranges. A queued client holds byte 1 while awaiting 0.
# Windows releases these on exit, including an unexpected client exit.
class Lease:
    def __init__(self, d):
        self.f = open(os.path.join(d, "slot.lock"), "a+b", buffering=0)  # noqa: SIM115 -- held for the launcher lifetime
        self.held = False

    def lock(self, n):
        self.f.seek(n)
        try:
            msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def unlock(self, n):
        self.f.seek(n)
        msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)

    def waiting(self):
        if not self.lock(1):
            return True
        self.unlock(1)
        return False

    def take(self, timeout, check=None):
        end = time.monotonic() + timeout
        while True:
            if check and check():
                return False
            if self.lock(1):
                break
            if time.monotonic() >= end:
                return False
            time.sleep(0.06)
        try:
            while True:
                if check and check():
                    return False
                if self.lock(0):
                    self.held = True
                    return True
                if time.monotonic() >= end:
                    return False
                time.sleep(0.06)
        finally:
            self.unlock(1)

    def drop(self):
        if self.held:
            self.unlock(0)
            self.held = False


def run(name, cmd):
    d = paths(name)
    pref = readjson(os.path.join(HERE, "settings.json"))
    settings = {**pref.get("defaults", {}), **pref.get("servers", {}).get(name, {})}
    idle = float(settings.get("idle_seconds", 180))
    wait = float(settings.get("wait_seconds", 25))
    handoff = settings.get("handoff", True)
    select = settings.get("select_tool", "")
    cachepath = os.path.join(d, "catalog.json")
    status = os.path.join(d, "active.json")
    lease = Lease(d)
    init = ready = None
    catalog = readjson(cachepath)

    def compatible(c):
        return bool(c.get("tools/list", {}).get("tools")) and c.get(
            "initialize", {}
        ).get("protocolVersion") == init["params"].get("protocolVersion")

    def cache_request(r):
        method = r.get("method")
        if method == "ping":
            answer(r, {})
            return True
        if method == "server/discover" and not init:
            error(r, "Method not found", -32601)
            return True
        if init and ready and "initialize" in catalog and "id" in r:
            # Codex may probe optional lists even if the server never advertised them.
            optional = {
                "resources/list": "resources",
                "resources/templates/list": "resourceTemplates",
                "prompts/list": "prompts",
            }
            if method in optional and method.split("/")[0] not in catalog[
                "initialize"
            ].get("capabilities", {}):
                answer(r, {optional[method]: []})
                return True
        if (
            method in MANAGED
            and method in catalog
            and not (r.get("params") or {}).get("cursor")
            and "id" in r
        ):
            answer(r, catalog[method])
            return True
        return False

    # Only small standard-library modules are loaded until the first live RPC.
    source = sys.stdin.buffer
    while True:
        line = source.readline()
        if not line:
            return
        r = json.loads(line)
        if r.get("method") == "initialize":
            init = r
            if not compatible(catalog):
                catalog = {}
                break
        if r.get("method") == "notifications/initialized":
            ready = r
            continue
        if cache_request(r):
            continue
        break

    import queue
    import subprocess
    import threading

    q = queue.Queue()
    ended = threading.Event()

    def client():
        try:
            while True:
                chunk = source.readline()
                if not chunk:
                    break
                q.put((None, chunk))
        finally:
            ended.set()
            q.put((None, None))

    def reader(worker):
        try:
            for chunk in worker.stdout:
                q.put((worker, chunk))
        finally:
            q.put((worker, None))

    proc = None
    pending = {}
    outgoing = set()
    selected = False
    needs_select = False
    last = time.monotonic()

    def write(msg):
        proc.stdin.write(encode(msg) + b"\n")
        proc.stdin.flush()

    def finish():
        nonlocal proc, needs_select, selected
        if proc:
            try:
                proc.stdin.close()
            except OSError:
                pass
            try:
                proc.wait(5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait()
            proc.stdout.close()
            proc = None
            if selected:
                needs_select = True
            selected = False
        if lease.held:
            try:
                os.unlink(status)
            except FileNotFoundError:
                pass
            lease.drop()

    def launch(replay):
        nonlocal proc
        command = cmd
        # CreateProcess searches the host interpreter directory before PATH.
        # A bare python command belongs to the user's server, not our private runtime.
        if cmd[0].casefold() in ("python", "python.exe", "pythonw", "pythonw.exe"):
            import shutil

            resolved = shutil.which(cmd[0])
            if not resolved:
                raise FileNotFoundError(
                    "Python for this MCP server is missing from PATH"
                )
            command = [resolved, *cmd[1:]]
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        atomic(
            status,
            encode(
                {
                    "launcher": os.getpid(),
                    "worker": proc.pid,
                    "started": int(time.time()),
                }
            ),
        )
        if replay:
            write(init)
            while True:
                ln = proc.stdout.readline()
                if not ln:
                    raise RuntimeError("Backend failed to initialize")
                response = json.loads(ln)
                if response.get("id") == init["id"] and "method" not in response:
                    if "error" in response:
                        raise RuntimeError("Server rejected initialization")
                    if (
                        response["result"]["protocolVersion"]
                        != catalog.get("initialize", init["params"])["protocolVersion"]
                    ):
                        raise RuntimeError("Protocol changed; refresh the catalog")
                    break
                if "id" in response:
                    raise RuntimeError(
                        "Unexpected server request during initialization"
                    )
            write(ready)
        threading.Thread(target=reader, args=(proc,), daemon=True).start()

    def incoming(r):
        nonlocal ready, init, last, catalog, needs_select
        method = r.get("method")
        if method == "initialize":
            init = r
        if method == "notifications/initialized":
            ready = r
        if not proc:
            if cache_request(r):
                return
            if method == "notifications/initialized":
                return
            if "id" not in r and method in (
                "notifications/cancelled",
                "notifications/progress",
            ):
                return

            def got_cache():
                nonlocal catalog
                if ended.is_set():
                    return True
                if method == "initialize":
                    fresh = readjson(cachepath)
                    if compatible(fresh):
                        catalog = fresh
                        return True
                return False

            if not lease.take(wait, got_cache):
                if ended.is_set():
                    return
                if cache_request(r):
                    return
                error(
                    r,
                    "Server busy in another session. Retry after its current operation finishes.",
                )
                return
            try:
                launch(bool(ready and method != "initialize"))
            except (
                OSError,
                ValueError,
                KeyError,
                RuntimeError,
                TypeError,
                IndexError,
            ) as exc:
                finish()
                error(r, "MCP startup failed: " + str(exc)[:240])
                return
        params = r.get("params") or {}
        tool = params.get("name") if method == "tools/call" else None
        if (
            needs_select
            and method in ("tools/call", "resources/read")
            and tool != select
        ):
            error(
                r,
                "Previous worker released. Select the target again with "
                + select
                + " before continuing.",
            )
            return
        if "id" in r:
            if method is not None:
                pending[r["id"]] = (method, tool, not params.get("cursor"))
            else:
                outgoing.discard(r["id"])
        last = time.monotonic()
        write(r)

    def response(ln):
        nonlocal last, selected, needs_select
        msg = json.loads(ln)
        last = time.monotonic()
        if "id" in msg and "method" in msg:
            outgoing.add(msg["id"])
        if "id" in msg and "method" not in msg:
            method, tool, first = pending.pop(msg["id"], (None, None, False))
            result = msg.get("result")
            if isinstance(result, dict):
                if select and tool == select and not result.get("isError"):
                    selected = True
                    needs_select = False
                # Never save tool calls, results of actions or data from resources/read.
                if (
                    first
                    and method in MANAGED
                    and not result.get("nextCursor")
                    and method not in catalog
                ):
                    catalog[method] = result
                    if "initialize" in catalog and "tools/list" in catalog:
                        atomic(cachepath, encode(catalog))
        sys.stdout.buffer.write(ln)
        sys.stdout.buffer.flush()

    try:
        q.put((None, line))
        threading.Thread(target=client, daemon=True).start()
        while True:
            try:
                origin, data = q.get(timeout=0.25 if proc else None)
            except queue.Empty:
                if proc and ready and not pending and not outgoing:
                    dt = time.monotonic() - last
                    if (idle > 0 and dt >= idle) or (
                        handoff and dt >= 0.3 and lease.waiting()
                    ):
                        finish()
                continue
            if origin is None:
                if not data:
                    break
                incoming(json.loads(data))
            elif origin is proc:
                if data:
                    response(data)
                else:
                    for rid in pending:
                        error(
                            {"id": rid}, "MCP worker exited; request was not replayed."
                        )
                    pending.clear()
                    outgoing.clear()
                    finish()
    finally:
        finish()


def auto_election():
    # No independent watcher process. If the leader closes another launcher can take over.
    try:
        profile = os.path.abspath(
            os.path.join(
                os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"),
                "config.toml",
            )
        )
        registered = readjson(os.path.join(HERE, "auto.json")).get("profile", "")
        if os.path.normcase(profile) != os.path.normcase(registered):
            return
        guard = Lease(HERE)
        while not guard.lock(2):
            time.sleep(10)
        sys.path.insert(0, HERE)
        from auto import watch

        watch()
    except (OSError, ValueError, ImportError, RuntimeError) as err:
        print("MCP Gate monitor stopped:", type(err).__name__, file=sys.stderr)


if __name__ == "__main__":
    if os.path.isfile(os.path.join(HERE, "auto.json")):
        import threading

        threading.Thread(target=auto_election, daemon=True).start()
    run(valid(sys.argv[1]), sys.argv[2:])
