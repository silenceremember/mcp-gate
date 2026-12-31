"""Exercise many simultaneous, long-lived Codex stdio connections."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
worker = """import json, os, sys
for data in sys.stdin:
    r=json.loads(data)
    if 'id' not in r:continue
    if r['method']=='initialize':
        print(json.dumps({'id':r['id'],'jsonrpc':'2.0','result':{'protocolVersion':'test'}}),flush=True)
        continue
    print(json.dumps({'id':r['id'],'jsonrpc':'2.0','result':{
        'cwd':os.getcwd(),'env':os.environ['SESSION_TEST'],'parent':os.getppid()
    }}),flush=True)
"""


def rpc(p, method, i):
    msg = {"jsonrpc": "2.0", "method": method, "params": {"protocolVersion": "test"}}
    if i:
        msg["id"] = i
    p.stdin.write(json.dumps(msg).encode() + b"\n")
    p.stdin.flush()
    if i:
        reply = json.loads(p.stdout.readline())
        assert "result" in reply, reply
        return reply["result"]
    return None


with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    for f in ("gate.py", "host.py", "auto.py", "manage.py"):
        shutil.copyfile(root / f, home / f)
    (home / "worker.py").write_text(worker)
    info = home / "state/host.json"
    seed = {
        "initialize": {"protocolVersion": "test", "capabilities": {"tools": {}}},
        "tools/list": {"tools": [{"name": "echo"}]},
    }
    clients = []
    for j in range(5):
        d = home / "state" / f"sample{j}"
        d.mkdir(parents=True)
        (d / "catalog.json").write_text(json.dumps(seed))
    try:
        for i in range(30):
            cwd = home / f"client{i}"
            cwd.mkdir()
            p = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-B",
                    home / "gate.py",
                    f"sample{i % 5}",
                    sys.executable,
                    home / "worker.py",
                ],
                env=dict(os.environ, CODEX_HOME=tmp, SESSION_TEST=str(i)),
                cwd=cwd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            clients.append(p)
        for p in clients:
            assert p.wait(25) == 0, p.stderr.read()
        pid = json.loads(info.read_bytes())["pid"]

        def count():
            output = subprocess.check_output(
                [
                    sys.executable,
                    "-I",
                    "-S",
                    "-B",
                    "-c",
                    "import sys; sys.path.insert(0,'.'); import host; print(host.status()['connections'])",
                ],
                cwd=home,
                env=dict(os.environ, CODEX_HOME=tmp),
            )
            return int(output)

        assert count() == 30
        for p in clients:
            rpc(p, "initialize", 1)
            rpc(p, "notifications/initialized", 0)
            assert rpc(p, "tools/list", 2) == seed["tools/list"]
        assert not list(home.glob("state/*/active.json"))
        print("30 connected clients, 30 launchers exited, one host", pid, flush=True)
        for i in (0, 1, 2, 3, 4, 25, 26, 27, 28, 29, 0):
            result = rpc(clients[i], "tools/call", 3)
            assert result == {
                "parent": pid,
                "env": str(i),
                "cwd": str(home / f"client{i}"),
            }
        for p in clients[:-1]:
            p.stdin.close()
        time.sleep(4)
        assert count() == 1
        assert rpc(clients[-1], "tools/call", 4)["parent"] == pid
        print("Per-client environment, server handoff and last connection OK")
    finally:
        for p in clients:
            p.stdin.close()
        for _ in range(140):
            if not info.exists():
                break
            time.sleep(0.1)
        assert not info.exists()
        time.sleep(0.5)
    print("Host shutdown OK")
