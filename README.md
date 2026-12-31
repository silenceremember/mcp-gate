# MCP Gate

Run local MCP servers on demand in Codex for Windows. One shared process keeps the connections open across chats. Workers start when a request needs them and shut down after three minutes of inactivity by default.

**[Download for Windows x64](https://github.com/silenceremember/mcp-gate/releases/latest/download/MCP-Gate-Setup.exe)** · [Portable ZIP](https://github.com/silenceremember/mcp-gate/releases/latest) · [Run the benchmark](#reproduce-the-test)

## 30 connections, one Gate process

With 30 open connections, Gate 0.3.0 used **17.3 MiB** of private RAM in this test. Gate 0.2.0 used **198.3 MiB**. Both versions exited after the last connection closed.

![Windows test output comparing Gate processes, private memory and commit at 5, 15 and 30 open connections](docs/screenshots/benchmark.png)

The test uses five simulated servers with cached tool lists. It measures Gate processes only. Running a real tool adds the memory used by its server.

## Setup

Run the installer once, then fully quit and reopen Codex. Setup installs Gate under `%LOCALAPPDATA%\MCP Gate`, finds your profile and enables automatic enrollment. It works offline and includes its own Python runtime. Each MCP server still needs its own dependencies.

Run the installer again to update or rescan. It migrates existing Gate launch commands, keeps your settings and exclusions, and turns enrollment back on. Windows may warn about the unsigned installer.

## Check your servers

```powershell
Set-Location "$env:LOCALAPPDATA\MCP Gate"
.\mcp-gate.cmd list
```

![Gate reports one host with 30 connections and five idle servers in the test profile](docs/screenshots/status.png)

Here, all five servers are **idle**. Gate answered discovery requests from its cache. **Running** means a worker holds the server slot. **Cold** means Gate still needs to discover the tools.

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

## Reproduce the test

From a Git clone with both release tags, run this on Windows x64 with Python 3.11 or newer.

```powershell
python -I -S -B tests\benchmark.py --list
```

[The benchmark](tests/benchmark.py) reads the two tags with `git show` and runs each in a temporary profile. It keeps the first five connections open while adding ten more, then another fifteen. Each client initializes and requests the tool list. The test verifies that the same 0.3.0 host handles every step and that no Gate processes remain after disconnect.

Windows reports private working set as **Private MiB** and private bytes as **Commit MiB**. The figures exclude Codex, console windows and the test driver. Each row is a single snapshot. Memory varies by machine and workload.

The terminal images show the benchmark output and the separate status output from `--list`, with color added for readability.

## Build and test

Build on Windows x64 with Python 3.11+ and the .NET Framework compiler. The build script downloads the [CPython 3.14.11 embeddable package](https://www.python.org/downloads/release/python-31411/), checks its SHA-256 and includes the distribution with its license. You can pass the original runtime ZIP as an argument for an offline build. The result is `dist\MCP-Gate-Setup.exe`.

```powershell
python.exe -I -S -B installer\build.py
python.exe -I -S -B tests\test_gate_core.py
python.exe -I -S -B tests\test_auto.py
python.exe -I -S -B tests\test_host.py
python.exe -I -S -B tests\test_setup.py
```

The tests use temporary profiles and synthetic servers.

| Test | What it checks |
| --- | --- |
| [Worker lifecycle](tests/test_gate_core.py) | Cold start, cached discovery, handoff, idle exit and reactivation |
| [Automatic enrollment](tests/test_auto.py) | New entries, name collisions, exclusions and opt-out |
| [Concurrent connections](tests/test_host.py) | 30 clients, separate environments and working directories, calls through the last connection and host shutdown |
| [Windows setup](tests/test_setup.py) | Installation, updates, migration, exclusions and restoration through the built EXE |
