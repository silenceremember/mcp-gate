import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path


def wait_stop(folder):
    for _ in range(110):
        if not (folder / "state/host.json").exists():
            time.sleep(0.4)
            return
        time.sleep(0.1)
    raise AssertionError("Shared Gate process did not shut down")


root = Path(__file__).resolve().parents[1]
fake_worker = """import time,os,json,sys
for s in sys.stdin:
 r=json.loads(s)
 if 'id' not in r:continue
 m=r['method']
 if m=='initialize':result={'protocolVersion':'2025-06-18','capabilities':{'tools':{}},'serverInfo':{'name':'sample','version':'1.0'}}
 elif m=='tools/list':result={'tools':[{'name':'echo','description':'Echo','inputSchema':{'type':'object'}}]}
 else:result={'text':'ok','pid':os.getpid()}
 print(json.dumps({'jsonrpc':'2.0','id':r['id'],'result':result}),flush=True)
"""


def rpc(p, method, i):
    v = {
        "jsonrpc": "2.0",
        "method": method,
        "params": {"protocolVersion": "2025-06-18"},
    }
    if i:
        v["id"] = i
    p.stdin.write(json.dumps(v).encode() + b"\n")
    p.stdin.flush()
    if i:
        return json.loads(p.stdout.readline())["result"]


with tempfile.TemporaryDirectory() as dr:
    home = Path(dr)
    stub = home / "worker.py"
    stub.write_text(fake_worker)
    for fname in ["gate.py", "manage.py", "auto.py", "host.py"]:
        shutil.copyfile(root / fname, home / fname)
    (home / "settings.json").write_text('{"defaults":{"idle_seconds":1.0}}')
    env = dict(os.environ, CODEX_HOME=dr)
    c = home / "config.toml"
    c.write_text(
        "[mcp_servers.sample]\ncommand="
        + json.dumps(sys.executable)
        + "\nargs = [\n"
        + json.dumps(str(stub))
        + ',\n]\n[mcp_servers.sample.env]\nVALUE="testing"\n[mcp_servers.other]\ncommand="other"\n'
    )

    def manage(*args):
        subprocess.run(
            [sys.executable, "-I", "-S", "-B", str(home / "manage.py"), *args],
            env=env,
            check=True,
        )

    before = tomllib.loads(c.read_text())
    manage("enable", "other", "sample")
    manage("list")
    d = tomllib.loads(c.read_text())["mcp_servers"]["sample"]
    p = subprocess.Popen(
        [d["command"], *d["args"]],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=env,
    )
    try:
        rpc(p, "initialize", 1)
        rpc(p, "notifications/initialized", 0)
        assert len(rpc(p, "tools/list", 2)["tools"]) == 1
        pid = rpc(p, "tools/call", 3)["pid"]
        assert (home / "state/sample/catalog.json").exists()
        catalog = json.loads((home / "state/sample/catalog.json").read_text())
        assert set(catalog) == {"initialize", "tools/list"}
        second = subprocess.Popen(
            [d["command"], *d["args"]],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=env,
        )
        try:
            rpc(second, "initialize", 1)
            rpc(second, "notifications/initialized", 0)
            assert rpc(second, "tools/list", 2) == catalog["tools/list"]
            status = home / "state/sample/active.json"
            assert json.loads(status.read_text())["worker"] == pid
            new_pid = rpc(second, "tools/call", 3)["pid"]
            assert new_pid != pid
            assert second.wait(5) == p.wait(5) == 0
            broker = json.loads((home / "state/host.json").read_bytes())["pid"]
            assert json.loads(status.read_text())["launcher"] == broker
            print("Cached discovery and handoff OK")
            time.sleep(2)
            assert not status.exists()
            assert rpc(second, "tools/call", 4)["pid"] != new_pid
        finally:
            second.stdin.close()
            assert second.wait(10) == 0

        for _ in range(60):
            if not status.exists():
                break
            time.sleep(0.1)
        assert not status.exists()
        assert rpc(p, "tools/call", 4)["pid"] != pid
        print("Cold start, idle exit and reactivation OK")
    finally:
        p.stdin.close()
        p.wait(10)
        wait_stop(home)
    manage("refresh", "sample")
    manage("disable", "other", "sample")
    assert before == tomllib.loads(c.read_text())
    print("manager config roundtrip OK")
