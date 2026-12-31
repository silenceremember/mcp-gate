"""Compare warm discovery on Windows using the two tagged releases in this clone."""

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("alpha", "beta", "gamma", "delta", "epsilon")
VERSIONS = ("v0.2.0", "v0.3.0")
STEPS = (5, 15, 30)
PROTOCOL = "2025-06-18"


def snapshot(home):
    # Scope both the process list and the memory counters to this test installation.
    script = r"""
    $ErrorActionPreference = "Stop"
    $root = $env:CODEX_HOME
    $gate = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine.Contains("$root\gate.py") -or
                       $_.CommandLine.Contains("$root\host.py") })
    if (!$gate.Count) { '[]'; exit 0 }
    $counters = @(Get-CimInstance Win32_PerfRawData_PerfProc_Process |
        Where-Object { $_.IDProcess -in $gate.ProcessId } |
        Select-Object IDProcess,WorkingSetPrivate,PrivateBytes)
    if ($counters.Count -ne $gate.Count) { throw 'Missing memory counters' }
    ConvertTo-Json -Compress -InputObject $counters
    """
    data = subprocess.check_output(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        env=dict(os.environ, CODEX_HOME=str(home)),
        timeout=30,
    )
    return json.loads(data)


def prepare(home, version):
    files = ["manage.py", "auto.py", "gate.py", "mcp-gate.cmd"]
    if version == "v0.3.0":
        files.append("host.py")
    for name in files:
        data = subprocess.check_output(["git", "show", f"{version}:{name}"], cwd=ROOT)
        (home / name).write_bytes(data)
    config = home / "config.toml"
    config.write_text(
        "".join(f'[mcp_servers.{n}]\ncommand="unused.exe"\n' for n in NAMES)
    )
    subprocess.run(
        [sys.executable, "-I", "-S", "-B", home / "manage.py", "auto-on"],
        cwd=home,
        env=dict(os.environ, CODEX_HOME=str(home)),
        stdout=subprocess.DEVNULL,
        check=True,
        timeout=15,
    )
    seed = {
        "initialize": {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}}},
        "tools/list": {"tools": [{"name": "echo", "inputSchema": {"type": "object"}}]},
    }
    for name in NAMES:
        folder = home / "state" / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "catalog.json").write_text(json.dumps(seed))
    return seed


def discover(p, seed):
    requests = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": PROTOCOL}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
    ]
    for req in requests:
        p.stdin.write(json.dumps({"jsonrpc": "2.0", **req}).encode() + b"\n")
    p.stdin.flush()
    for key in ("initialize", "tools/list"):
        assert json.loads(p.stdout.readline())["result"] == seed[key]


def measure(version, show_list):
    with tempfile.TemporaryDirectory(prefix="MCP Gate bench ") as tmp:
        home = Path(tmp)
        env = dict(os.environ, CODEX_HOME=tmp)
        seed = prepare(home, version)
        clients = []
        host = None
        try:
            for count in STEPS:
                previous = len(clients)
                for i in range(previous, count):
                    clients.append(
                        subprocess.Popen(
                            [
                                sys.executable,
                                "-I",
                                "-S",
                                "-B",
                                home / "gate.py",
                                NAMES[i % len(NAMES)],
                                "unused.exe",
                            ],
                            cwd=home,
                            env=env,
                            stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                        )
                    )
                for p in clients[previous:]:
                    discover(p, seed)
                if version == "v0.3.0":
                    for p in clients:
                        assert p.wait(15) == 0
                    current = json.loads((home / "state/host.json").read_bytes())["pid"]
                    assert host is None or current == host
                    host = current
                    expected = {host}
                else:
                    expected = {p.pid for p in clients}
                time.sleep(1)
                records = snapshot(home)
                assert {r["IDProcess"] for r in records} == expected
                assert not list(home.glob("state/*/active.json"))
                show(version, count, records)
                if count == STEPS[-1] and host:
                    result = subprocess.check_output(
                        [str(home / "mcp-gate.cmd"), "list"],
                        cwd=home,
                        env=env,
                        timeout=10,
                    )
                    assert f"Open connections: {count}".encode() in result
                    if show_list:
                        print(
                            result.decode("ascii").replace("\r\n", "\n").strip(),
                            file=sys.stderr,
                            flush=True,
                        )
        finally:
            for p in clients:
                p.stdin.close()
            for p in clients:
                p.wait(12)
                p.stdout.close()
            for _ in range(100):
                if not (home / "state/host.json").exists():
                    break
                time.sleep(0.1)
        records = snapshot(home)
        assert not records, "Gate is still running after disconnect"
        show(version, 0, records)


def show(version, count, records):
    ram = sum(r["WorkingSetPrivate"] for r in records) / 2**20
    commit = sum(r["PrivateBytes"] for r in records) / 2**20
    print(
        f"{version:<11}{count:>7}{len(records):>11}{ram:>14.1f}{commit:>14.1f}",
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--list",
        action="store_true",
        help="Also print Gate status at 30 connections to stderr",
    )
    args = parser.parse_args()
    if not __debug__:
        sys.exit("Run without -O to keep the test assertions enabled.")
    print(
        f"Windows build {sys.getwindowsversion().build}    Python {platform.python_version()}    5 cached servers\n"
    )
    print("Release    Clients  Processes   Private MiB    Commit MiB")
    print("-" * 57)
    for tag in VERSIONS:
        measure(tag, args.list)
        print()
    print("PASS   Cached discovery and shutdown verified.")
