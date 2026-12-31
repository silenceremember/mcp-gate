"""Auto-enrollment of local user-configured Codex stdio entries. No commands run here."""

import json
import os
import sys
import time
import tomllib
from pathlib import Path

from gate import atomic, encode, paths, valid
from manage import base, config, gate, modify, root

prefs = root / "auto.json"
report = root / "auto-status.json"
BUILTIN = {
    "node_repl",
    "cua_repl",
    "codex_apps",
    "openai_apps",
    "computer_use",
    "chatgpt_apps",
}


def options():
    if prefs.is_file():
        obj = json.loads(prefs.read_text(encoding="utf-8-sig"))
        if obj.get("profile") != str(config.absolute()):
            raise ValueError("This Gate installation belongs to another Codex profile.")
        return obj
    return {"enabled": False, "profile": str(config.absolute()), "exclude": []}


def select(name, spec, skip):
    try:
        valid(name)
    except ValueError:
        return False
    if name.casefold() in BUILTIN or name in skip or not spec.get("enabled", True):
        return False
    if not spec.get("command") or spec.get("url") or spec.get("required"):
        return False
    if spec.get("environment_id", "local") != "local" or spec.get("auth"):
        return False
    if Path(spec["command"]).name.lower() in {
        "node_repl.exe",
        "node_repl",
        "codex.exe",
        "codex",
        "cua_repl.exe",
    }:
        return False
    if any(
        Path(a).name.lower() in ("gate.py", "on_demand.py")
        for a in spec.get("args", [])
        if isinstance(a, str)
    ):
        return False
    return base(name, spec)[0] == "direct"


def prior_gate(name, spec):
    args = spec.get("args", [])
    if len(args) < 6 or args[:3] != ["-I", "-S", "-B"] or args[4] != name:
        return None
    script = Path(args[3])
    if not script.is_absolute() or script.name.lower() != "gate.py":
        return None
    if str(script).startswith("\\\\") or not spec.get("command"):
        return None
    return script.parent


def sync(*, upgrade=False):
    o = options()
    if not o.get("enabled"):
        return []
    if not config.is_file() or config.is_symlink():
        return []
    data = config.read_bytes()
    text = data.decode("utf-8-sig")
    parsed = tomllib.loads(text)
    servers = parsed.get("mcp_servers", {})
    changed = []
    skipped = []
    for name, spec in servers.items():
        prior = prior_gate(name, spec) if upgrade else None
        if prior:
            if prior == root and Path(spec["command"]) == Path(sys.executable):
                continue
            original = spec["args"][5:]
            spec_to_check = {**spec, "command": original[0], "args": original[1:]}
        else:
            spec_to_check = spec
        if not select(name, spec_to_check, o.get("exclude", [])):
            continue
        # NTFS is normally case-insensitive; avoid sharing a cache across names.
        if sum(n.casefold() == name.casefold() for n in servers) != 1:
            skipped.append(name)
            continue
        original = [spec_to_check["command"], *spec_to_check.get("args", [])]
        new = [sys.executable, "-I", "-S", "-B", str(gate), name, *original]
        try:
            candidate = modify(text, name, new)
            expected = {
                **parsed,
                "mcp_servers": {
                    **servers,
                    name: {**spec, "command": new[0], "args": new[1:]},
                },
            }
            if tomllib.loads(candidate) != expected:
                raise ValueError("unsupported syntax")
        except (ValueError, TypeError):
            skipped.append(name)
            continue
        text = candidate
        spec["command"] = new[0]
        spec["args"] = new[1:]
        changed.append(name)
    if changed:
        if tomllib.loads(text) != parsed:
            raise ValueError("Unexpected changes")
        newdata = (
            b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b""
        ) + text.encode("utf8")
        tmp = config.with_name("config.gate-" + str(os.getpid()) + ".tmp")
        with tmp.open("xb") as f:
            f.write(newdata)
        try:
            if config.is_symlink() or config.read_bytes() != data or options() != o:
                raise RuntimeError("configuration changed")
            for n in changed:
                (Path(paths(n)) / "catalog.json").unlink(missing_ok=True)
            os.replace(tmp, config)
        finally:
            tmp.unlink(missing_ok=True)
    if changed or skipped:
        try:
            atomic(
                report,
                encode(
                    {
                        "time": int(time.time()),
                        "enrolled": changed,
                        "unsupported": skipped,
                    }
                ),
            )
        except OSError:
            pass  # The config has already been committed.
    return changed


def set_auto(enabled):
    o = options()
    o["enabled"] = enabled
    atomic(prefs, encode(o))
    return sync() if enabled else []


def override(names, exclude):
    o = options()
    skip = set(o.get("exclude", []))
    if exclude:
        skip.update(names)
    else:
        skip.difference_update(names)
    o["exclude"] = sorted(skip)
    atomic(prefs, encode(o))


def stamp():
    return tuple(
        (s.st_mtime_ns, s.st_size, s.st_ino)
        for s in (p.stat() for p in (config, prefs))
    )


def watch():
    # Only the elected launcher watches the profile. Edits must settle first.
    previous = None
    done = None
    while True:
        try:
            current = stamp()
            if previous == current and current != done:
                sync()
                done = current
            previous = current
        except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
            try:
                atomic(
                    report,
                    encode({"time": int(time.time()), "error": type(exc).__name__}),
                )
            except OSError:
                pass
            time.sleep(8)
        time.sleep(2)
