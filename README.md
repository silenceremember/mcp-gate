# MCP Gate

Run local MCP servers on demand in Codex for Windows.

One shared Gate process handles open Codex connections on Windows. Each connection keeps its own input, output, working directory and environment. Gate starts at most one worker per registered server name in an installation. After the first successful discovery, it can answer from a local catalog until the chat needs a live server.

## [Download MCP Gate for Windows x64](https://github.com/silenceremember/mcp-gate/releases/latest/download/MCP-Gate-Setup.exe)

**Run the EXE once, then restart Codex.** Setup finds your Codex profile, installs Gate in `%LOCALAPPDATA%\MCP Gate` and enables automatic management of eligible local servers. The final dialog lists the servers it found. Setup works offline, runs under your user account and includes a private Python runtime. It leaves system Python and PATH alone.

Each server still needs its own dependencies. Gate can release session state when a server goes idle. Use `disable NAME` for servers that must stay connected.

Run setup again to update or rescan. It keeps settings and exclusions, migrates existing Gate launch commands and enables automatic enrollment again. When upgrading from 0.2 or earlier, fully quit and reopen Codex once. Processes started by the old version keep their existing connections until the client closes. Windows may show a publisher warning for this unsigned installer.

## Managing servers

Open PowerShell and check the current status.

```powershell
Set-Location "$env:LOCALAPPDATA\MCP Gate"
.\mcp-gate.cmd list
```

The list shows the shared host PID and connection count when active. The first connection starts the server to learn its tools. A **cold** entry has no saved catalog yet. **Idle** means the server slot is free. **Running** means a launcher holds the slot.

## How connections work

Codex launches a short-lived adapter for each stdio connection. The adapter hands the Windows pipe handles to the shared host over an authenticated local named pipe and exits. New chats can briefly show several adapters during startup. The host exits about three seconds after the last connection closes and its workers finish shutting down.

Open connections still need memory for streams, threads and metadata. The number of long-lived Gate processes stays at one per installation. Server executables and their own subprocesses are separate.

## Automatic enrollment

```powershell
.\mcp-gate.cmd auto-on
```

Setup runs this step for you. The shared host watches for edits while connections are open. Run `sync` to check immediately with automatic setup enabled. Restart Codex to apply changes to existing connections. If you start with no managed servers, rerun setup after adding your first eligible one.

Automatic setup skips HTTP entries, required or disabled servers, remote environments, known built-ins, explicit auth entries and names that collide on Windows. It only considers local commands already in the user configuration. A server can pass these checks and still depend on a persistent session.

| Command | Effect |
| --- | --- |
| `list` | Show server states and automatic exclusions |
| `enable NAME` | Wrap a server and clear its exclusion |
| `disable NAME` | Restore direct startup and exclude the server from automatic setup |
| `refresh NAME` | Clear a catalog after a server or tool update |
| `auto-off` | Stop automatic enrollment and keep existing wrappers |
| `restore` | Turn off enrollment and restore all managed startup commands |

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
| `select_tool` | unset | Require reselection after this connection releases a worker on which the tool succeeded. The package includes an example for Unity. |

## Local files

Gate reads `config.toml` in `CODEX_HOME` or `%USERPROFILE%\.codex`. It rewrites `command` and `args` in standard `[mcp_servers.NAME]` sections, keeping the original command inside the argument list. Use a separate Gate folder per profile. Keep the folder in place while enabled.

Discovery responses can include private tool descriptions, resource names and server metadata. The running host also keeps a temporary local authentication key in its state directory. Treat `state`, `auto.json` and `auto-status.json` as private. Gate does not cache tool calls, tool results or resource contents. It installs no Windows service and opens no listening port.

## Removal

Run `.\mcp-gate.cmd restore` in the installation folder, restart Codex and confirm the servers are direct with `.\mcp-gate.cmd list`. You can now delete the MCP Gate folder.

## Portable version

The [release ZIP](https://github.com/silenceremember/mcp-gate/releases/latest) requires Python 3.11 or newer on PATH. Extract it to a permanent folder, open PowerShell there and run `.\mcp-gate.cmd auto-on` or `.\mcp-gate.cmd enable NAME`. Restart Codex.

## Build and test

Build on Windows x64 with Python 3.11+ and the .NET Framework compiler. The build script downloads the [CPython 3.14.11 embeddable package](https://www.python.org/downloads/release/python-31411/), checks its SHA-256 and includes the distribution with its license. You can pass the original runtime ZIP as an argument for an offline build. The result is `dist\MCP-Gate-Setup.exe`.

```powershell
python.exe -I -S -B installer\build.py
python.exe -I -S -B tests\test_gate_core.py
python.exe -I -S -B tests\test_auto.py
python.exe -I -S -B tests\test_host.py
python.exe -I -S -B tests\test_setup.py
```

Tests use isolated temporary profiles and synthetic servers. The host test opens 30 connections across five server names and checks worker isolation, adapter exit and host shutdown. The setup test launches the built EXE with `--quiet` and checks migration, repeat installation, automatic enrollment and restoration.
