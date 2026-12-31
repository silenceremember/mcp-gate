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
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    for n in ("gate.py", "auto.py", "manage.py", "host.py"):
        shutil.copyfile(root / n, d / n)
    env = dict(os.environ, CODEX_HOME=tmp)
    c = d / "config.toml"
    seed = """[mcp_servers.node_repl]
command="built-in"
[mcp_servers.web]
url="https://example.invalid/"
[mcp_servers.suspended]
enabled=false
command="off"
[mcp_servers.mandatory]
required=true
command="req"
[mcp_servers.remote]
command="remote"
environment_id="remote"
[mcp_servers.Collision]
command="one"
[mcp_servers.collision]
command="two"
[mcp_servers.aux]
command="device"
[mcp_servers.already]
command="python"
args=["gate.py"]
[mcp_servers.safe]
command="safe.exe"
args=["test"]
[mcp_servers.safe.env]
TEST="a"
"""
    c.write_text(seed)

    def manage(*args):
        subprocess.run(
            [sys.executable, "-I", "-B", "-S", d / "manage.py", *args],
            env=env,
            check=True,
        )

    def servers():
        return tomllib.loads(c.read_text())["mcp_servers"]

    manage("auto-on")
    initial = servers()
    for k, v in tomllib.loads(seed)["mcp_servers"].items():
        if k != "safe":
            assert initial[k] == v
    a = initial["safe"]
    assert a["args"][-2:] == ["safe.exe", "test"] and a["env"] == {"TEST": "a"}
    p = subprocess.Popen(
        [a["command"], *a["args"]],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        c.write_text(
            c.read_text()
            + '\n[mcp_servers.new-one]\ncommand="not_a_real_command.exe"\nargs=["-t"]\n'
        )
        for _ in range(16):
            if servers()["new-one"]["command"] == sys.executable:
                break
            time.sleep(0.5)
        assert servers()["new-one"]["args"][-2:] == ["not_a_real_command.exe", "-t"]
        print("automatic pickup OK")
        manage("disable", "new-one")
        manage("sync")
        assert servers()["new-one"]["command"] == "not_a_real_command.exe"
        manage("enable", "new-one")
        manage("auto-off")
        c.write_text(c.read_text() + '\n[mcp_servers.third]\ncommand="third.exe"\n')
        time.sleep(4.5)
        assert servers()["third"]["command"] == "third.exe"
        manage("list")
    finally:
        p.stdin.close()
        p.wait(8)
    assert p.returncode == 0
    wait_stop(d)
