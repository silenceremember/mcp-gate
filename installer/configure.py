"""Configure the installed copy after the runtime and scripts are in place."""

import json
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from auto import options, prefs, prior_gate, sync
from gate import atomic, encode
from manage import base, config, root


def setup():
    if config.is_symlink() or not config.is_file():
        raise ValueError("Setup requires a regular Codex config.toml file.")
    servers = tomllib.loads(config.read_text(encoding="utf-8-sig")).get(
        "mcp_servers", {}
    )
    if not isinstance(servers, dict) or any(
        not isinstance(s, dict) for s in servers.values()
    ):
        raise ValueError("Check the mcp_servers section of config.toml.")
    options_now = options()
    old_prefs = prefs.read_bytes() if prefs.exists() else None
    settings = root / "settings.json"
    current = settings.read_bytes()
    json.loads(current)
    previous = {
        path for n, s in servers.items() if (path := prior_gate(n, s)) and path != root
    }
    migrated_settings = None
    if old_prefs is None and len(previous) == 1:
        old = previous.pop()
        if (old / "auto.json").is_file():
            old_options = json.loads((old / "auto.json").read_bytes())
            if Path(old_options.get("profile", "")) == config.absolute():
                options_now["exclude"] = old_options.get("exclude", [])
                if (old / "settings.json").is_file():
                    migrated_settings = (old / "settings.json").read_bytes()
                    json.loads(migrated_settings)

    options_now["enabled"] = True
    try:
        if migrated_settings is not None:
            atomic(settings, migrated_settings)
        atomic(prefs, encode(options_now))
        sync(upgrade=True)
    except Exception:
        if old_prefs is None:
            prefs.unlink(missing_ok=True)
        else:
            atomic(prefs, old_prefs)
        if migrated_settings is not None:
            atomic(settings, current)
        raise

    servers = tomllib.loads(config.read_text(encoding="utf-8-sig")).get(
        "mcp_servers", {}
    )
    names = [
        n
        for n, s in servers.items()
        if s.get("command") and s.get("enabled", True) and base(n, s)[0] == "gate"
    ]
    print("MCP Gate installed\n")
    if names:
        print(f"Managed servers ({len(names)})")
        print(", ".join(names[:12]) + (" …" if len(names) > 12 else ""))
        print("\nAutomatic enrollment is on. Restart Codex to apply changes.")
        print("Servers can lose session state when released.")
    else:
        print("No eligible local servers yet. Run setup again after adding one.")


if __name__ == "__main__":
    try:
        setup()
    except tomllib.TOMLDecodeError:
        print("Invalid Codex config.toml. Correct the TOML and run setup again.")
        sys.exit(1)
    except (ValueError, OSError, RuntimeError, TypeError, KeyError) as exc:
        print("Could not configure MCP Gate.\n" + str(exc)[:240])
        sys.exit(1)
