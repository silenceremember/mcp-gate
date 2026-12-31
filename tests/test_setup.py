"""Exercise the actual setup binary in an isolated Windows profile."""

import json
import os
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
exe = root / "dist" / "MCP-Gate-Setup.exe"
with tempfile.TemporaryDirectory(prefix="Gate test ") as tmp:
    home = Path(tmp) / "Профиль"
    home.mkdir()
    env = dict(os.environ, CODEX_HOME=str(home), LOCALAPPDATA=tmp)
    config = home / "config.toml"
    installed = Path(tmp) / "MCP Gate"
    cli = installed / "mcp-gate.cmd"
    prefs = installed / "auto.json"

    def run(*args, ok=True):
        result = subprocess.run(args, cwd=home, env=env, timeout=30, check=False)
        assert result.returncode == (0 if ok else 1), result.returncode

    def setup(ok=True):
        run(exe, "--quiet", ok=ok)

    def read():
        return tomllib.loads(config.read_text(encoding="utf-8-sig"))

    setup(ok=False)
    assert not config.exists() and not installed.exists()
    config.write_bytes(b"bad = [\r\n")
    setup(ok=False)
    assert config.read_bytes() == b"bad = [\r\n" and not prefs.exists()
    config.write_text(
        """# keep comments
[mcp_servers.local]
command="python.exe"
args=["worker.py"]
[mcp_servers.local.env]
TEST="yes"
[mcp_servers.web]
url="https://example.invalid"
[mcp_servers.required]
command="keep"
required=true
[mcp_servers.off]
command="keep"
enabled=false
""",
        encoding="utf-8-sig",
    )
    before = read()
    setup()
    active = read()["mcp_servers"]
    for key in ("web", "required", "off"):
        assert active[key] == before["mcp_servers"][key]
    assert config.read_bytes().startswith(b"\xef\xbb\xbf# keep comments")
    spec = active["local"]
    assert spec["args"][-2:] == ["python.exe", "worker.py"]
    assert Path(spec["command"]).is_relative_to(installed)
    assert spec["env"] == {"TEST": "yes"}
    assert json.loads(prefs.read_bytes())["enabled"]
    wrapped = config.read_bytes()
    setup()
    assert config.read_bytes() == wrapped
    (home / "worker.py").write_text("""import json,sys
for line in sys.stdin:
    r=json.loads(line)
    if "id" not in r:continue
    print(json.dumps({"jsonrpc":"2.0","id":r["id"],"result":{"exe":sys.executable}}),flush=True)
""")
    # Keep stdin open while the worker answers.
    with subprocess.Popen(
        [spec["command"], *spec["args"]],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=env,
        cwd=home,
    ) as launcher:
        launcher.stdin.write(
            b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"test"}}\n'
        )
        launcher.stdin.flush()
        reply = json.loads(launcher.stdout.readline())
        assert Path(reply["result"]["exe"]) == Path(sys.executable), reply
        setup()
        config.write_text(
            config.read_text(encoding="utf-8-sig")
            + '\n[mcp_servers.new]\ncommand="new.exe"\n',
            encoding="utf-8-sig",
        )
        for _ in range(24):
            if read()["mcp_servers"]["new"]["command"] == spec["command"]:
                break
            time.sleep(0.5)
        assert read()["mcp_servers"]["new"]["args"][-1] == "new.exe"
        before["mcp_servers"]["new"] = {"command": "new.exe"}
        launcher.stdin.close()
        assert launcher.wait(10) == 0
    wait_stop(installed)
    run(cli, "disable", "local", "new")
    setup()
    assert read() == before
    run(cli, "enable", "local")
    run(cli, "restore")
    assert read() == before and not json.loads(prefs.read_bytes())["enabled"]
    print("Install, repeat, live upgrade, interpreter, exclusions and restore OK")

with tempfile.TemporaryDirectory(prefix="Gate migration ") as tmp:
    env = dict(os.environ, CODEX_HOME=tmp, LOCALAPPDATA=tmp)
    legacy = Path(tmp) / "portable"
    legacy.mkdir()
    config = Path(tmp) / "config.toml"
    installed = Path(tmp) / "MCP Gate"
    (legacy / "auto.json").write_text(
        json.dumps({"profile": str(config), "enabled": True, "exclude": ["skip"]})
    )
    (legacy / "settings.json").write_text('{"defaults":{"idle_seconds":70}}')
    args = ["-I", "-S", "-B", str(legacy / "gate.py"), "server", "example.exe", "-a"]
    config.write_text(
        '[mcp_servers.server]\ncommand="python.exe"\nargs='
        + json.dumps(args)
        + '\n[mcp_servers.skip]\ncommand="skip.exe"\n'
    )
    subprocess.run([exe, "--quiet"], env=env, check=True, timeout=30)
    current = tomllib.loads(config.read_text(encoding="utf-8"))["mcp_servers"]
    assert current["skip"] == {"command": "skip.exe"}
    assert current["server"]["args"] == [
        *args[:3],
        str(installed / "gate.py"),
        *args[4:],
    ]
    assert (
        json.loads((installed / "settings.json").read_bytes())["defaults"][
            "idle_seconds"
        ]
        == 70
    )
    print("Portable settings, exclusions and migration OK")
