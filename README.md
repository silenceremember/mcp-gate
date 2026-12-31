# MCP Gate

Run local MCP servers on demand in Codex for Windows.

Opening several Codex chats can leave several copies of the same server in memory. MCP Gate gives each connection a small Python launcher and allows one active server process per registered name in a Gate installation. After the first successful discovery, launchers can answer from a local catalog until a request needs the server.

**Windows · Python 3.11 or newer · Standard library only**

## Getting started

[Download MCP Gate](https://github.com/silenceremember/mcp-gate/releases/latest) and extract the ZIP into a permanent, writable folder under your user account. Open PowerShell there. Make sure `python.exe` is on your PATH.

```powershell
python.exe --version
.\mcp-gate.cmd list
```

Choose a local stdio server from the list. This example uses a server named `blender`.

```powershell
.\mcp-gate.cmd enable blender
```

Restart Codex and run `list` again. The first connection starts the server to learn its tools. A **cold** entry has no saved catalog yet. **Idle** means the server slot is free. **Running** means a launcher holds the slot.

## Automatic setup

```powershell
.\mcp-gate.cmd auto-on
```

This opts in all eligible servers already configured in the user profile. While at least one Gate launcher is open, one launcher watches for further edits. Run `sync` to check immediately with automatic setup enabled. Restart Codex to apply changes to existing connections.

Automatic setup skips HTTP entries, required or disabled servers, remote environments, known built-ins, explicit auth entries and names that collide on Windows. It only considers local commands already in the user configuration. A server can pass these checks and still depend on a persistent session.

| Command | Effect |
| --- | --- |
| `list` | Show server states and automatic exclusions |
| `enable NAME` | Wrap a server and clear its exclusion |
| `disable NAME` | Restore direct startup and exclude the server from automatic setup |
| `refresh NAME` | Clear a catalog after a server or tool update |
| `auto-off` | Stop automatic enrollment and keep existing wrappers |

You can pass several names to `enable`, `disable` or `refresh`.

## When to use it

Gate works best with servers that can restart between calls. A waiting chat gets a fresh server after the current one finishes its requests and releases the slot. If the wait expires, the caller receives a busy error. A failed tool call is never replayed automatically.

**Server memory is lost on idle shutdown or handoff.** Keep servers that rely on persistent logins, subscriptions, background jobs or in-memory project selection in direct mode. A server that returns paginated tool lists may still start during discovery.

Edit `settings.json` and restart Codex to change the defaults. Individual entries under `servers` override `defaults` by registered name.

| Setting | Default | Meaning |
| --- | --- | --- |
| `idle_seconds` | 180 | Release an inactive server after this many seconds. Zero disables idle shutdown. |
| `wait_seconds` | 25 | Maximum wait for another connection to release the slot. |
| `handoff` | true | Allow an idle worker to yield to another connection before the idle timeout. |
| `select_tool` | unset | Require reselection after this launcher releases a worker on which the tool succeeded. The package includes an example for Unity. |

## Local files

Gate reads `config.toml` in `CODEX_HOME` or `%USERPROFILE%\.codex`. It rewrites `command` and `args` in standard `[mcp_servers.NAME]` sections, keeping the original command inside the argument list. Use a separate Gate folder per profile. Keep the folder in place while enabled.

Discovery responses can include private tool descriptions, resource names and server metadata. Treat `state`, `auto.json` and `auto-status.json` as private. Gate does not cache tool calls, tool results or resource contents. It installs no Windows service and opens no listening port.

## Removal

Run `auto-off`, use `list` to find the managed names, then run `disable` for each one. Restart Codex and check that the entries are direct before removing the folder.

## Tests

Both checks use temporary Codex profiles and synthetic servers on Windows.

```powershell
python.exe -I -S -B tests\test_gate_core.py
python.exe -I -S -B tests\test_auto.py
```
