"""MCP Gate manager for user-level Codex stdio registrations."""

import argparse
import json
import os
import re
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gate import Lease, paths, valid

root = Path(__file__).resolve().parent
gate = root / "gate.py"
config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"


def base(name, s):
    if "command" not in s:
        raise ValueError(name + ": stdio only")
    command = [s["command"], *s.get("args", [])]
    if len(command) > 6 and command[1:4] == ["-I", "-S", "-B"] and command[5] == name:
        if Path(command[4]) == gate:
            return "gate", command[6:]
        if Path(command[4]) == root / "on_demand.py":
            return "old", command[6:]
    return "direct", command


def modify(text, name, argv):
    n = re.escape(name)
    section = re.search(
        r"""(?ms)^[ \t]*\[mcp_servers\.(?:"""
        + n
        + '|"'
        + n
        + '"|'
        + repr(name)
        + r""")\][^\n]*\n(.*?)(?=^\s*\[mcp_servers\.|^\[[\w"']|\Z)""",
        text,
    )
    if not section:
        raise ValueError("Expected standard [mcp_servers." + name + "] section")
    lines = section[1].splitlines(keepends=True)
    inserted = False
    out = []
    i = 0
    nl = "\r\n" if "\r\n" in text else "\n"
    while i < len(lines):
        line = lines[i]
        i += 1
        if not re.match(r"^\s*(command|args)\s*=", line):
            out.append(line)
            continue
        while True:
            try:
                tomllib.loads(line)
                break
            except tomllib.TOMLDecodeError:
                if i >= len(lines):
                    raise
                line += lines[i]
                i += 1
        if not inserted:
            out.append("command = " + json.dumps(argv[0], ensure_ascii=False) + nl)
            if len(argv) > 1:
                out.append("args = " + json.dumps(argv[1:], ensure_ascii=False) + nl)
            inserted = True
    if not inserted:
        raise ValueError("Command not found")
    return text[: section.start(1)] + "".join(out) + text[section.end(1) :]


def main():
    parser = argparse.ArgumentParser(
        description="Manage local stdio servers in Codex config.toml. No server starts during configuration."
    )
    parser.add_argument(
        "action",
        choices=[
            "list",
            "enable",
            "disable",
            "refresh",
            "auto-on",
            "auto-off",
            "sync",
            "restore",
        ],
    )
    parser.add_argument("servers", nargs="*")
    args = parser.parse_args()
    action = args.action
    restoring = action == "restore"
    if config.is_symlink():
        raise ValueError("Symlinked config is not supported")
    original = config.read_bytes()
    text = original.decode("utf-8-sig")
    parsed = tomllib.loads(text)
    servers = parsed.get("mcp_servers", {})
    from auto import options, override, set_auto, sync

    if action == "restore":
        if args.servers:
            parser.error("restore does not take server names")
        options()
        args.servers = [
            n for n, s in servers.items() if "command" in s and base(n, s)[0] == "gate"
        ]
        set_auto(False)
        if not args.servers:
            print("No managed servers.")
            return
        action = "disable"
    if action in ("auto-on", "auto-off", "sync"):
        if args.servers:
            parser.error("This command does not take server names")
        added = sync() if action == "sync" else set_auto(action == "auto-on")
        print(
            "Auto:",
            "on" if options()["enabled"] else "off",
            "Added:",
            ", ".join(added) or "-",
        )
        return
    if action == "list":
        from host import status

        shared = status()
        if shared:
            print(
                "Host PID:", shared["pid"], "Open connections:", shared["connections"]
            )
        else:
            print("Shared host: idle")
        opt = options()
        print(
            "Auto:",
            "on" if opt["enabled"] else "off",
            "Excluded:",
            ", ".join(opt["exclude"]) or "-",
        )

        for name, spec in servers.items():
            state = base(name, spec)[0] if "command" in spec else "http"
            if state == "gate":
                d = paths(name)
                lease = Lease(d)
                if lease.lock(0):
                    lease.unlock(0)
                    state += " idle"
                else:
                    state += " running"
                if not os.path.isfile(os.path.join(d, "catalog.json")):
                    state += " (cold)"
            print(
                f"{name:24} {state}"
                + (" [disabled in Codex]" if not spec.get("enabled", True) else "")
            )
        return
    if not args.servers:
        parser.error("Specify the server name(s) explicitly.")
    targets = []
    for name in dict.fromkeys(args.servers):
        valid(name)
        if name.casefold() in (
            "node_repl",
            "cua_repl",
            "codex_apps",
            "openai_apps",
            "computer_use",
            "chatgpt_apps",
        ):
            raise ValueError("Built-in integration is excluded")
        spec = servers[name]
        mode, original_cmd = base(name, spec)
        if action == "refresh":
            if mode != "gate":
                raise ValueError("Not managed: " + name)
            targets.append(name)
            continue
        if action == "enable":
            if sum(n.casefold() == name.casefold() for n in servers) != 1:
                raise ValueError("Server names must be unique ignoring case")
            if (
                spec.get("auth")
                or any(
                    Path(a).name.lower() in ("gate.py", "on_demand.py")
                    for a in spec.get("args", [])
                )
                and mode == "direct"
            ):
                raise ValueError(
                    "Check auth settings and existing launchers before enabling"
                )
            if mode == "gate":
                continue
            if spec.get("required") or spec.get("environment_id", "local") != "local":
                raise ValueError("Use optional local stdio servers only")
            argv = [sys.executable, "-I", "-S", "-B", str(gate), name, *original_cmd]
            if mode == "direct":
                targets.append(name)
        else:
            if mode == "direct":
                continue
            argv = original_cmd
        spec["command"] = argv[0]
        if len(argv) > 1:
            spec["args"] = argv[1:]
        else:
            spec.pop("args", None)
        text = modify(text, name, argv)
    if tomllib.loads(text) != parsed:
        raise ValueError("Unexpected TOML change. No edits made.")
    for name in targets:
        cache = Path(paths(name)) / "catalog.json"
        cache.unlink(missing_ok=True)
    data = (
        b"\xef\xbb\xbf" if original.startswith(b"\xef\xbb\xbf") else b""
    ) + text.encode("utf-8")
    if action == "disable" and not restoring:
        override(args.servers, True)
    if data != original:
        tmp = config.with_name("config.mcp-" + str(os.getpid()) + ".tmp")
        with tmp.open("xb") as f:
            f.write(data)
        try:
            if config.is_symlink() or config.read_bytes() != original:
                raise ValueError("Config was edited by another process, retry.")
            os.replace(tmp, config)
        finally:
            tmp.unlink(missing_ok=True)
    if action == "enable":
        override(args.servers, False)
    print("OK", action, *args.servers)


if __name__ == "__main__":
    main()
