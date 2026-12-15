# woden-mcp (T15): read-only MCP server

`woden-mcp` is a small MCP server for the Woden bot. It speaks MCP over stdio (JSON-RPC 2.0, one JSON message per line).
It uses the Python standard library only. It adds no dependency. The `mcp` SDK is not needed on the server side.

## What it does

- It exposes 9 read tools. The limit is 9 (no free slot left). Each tool has `readOnlyHint: true`.
- Each tool runs an existing read command as a subprocess, or reads one state file.
- The result keeps `source`, `asOf` and `stale` from the command. File tools add `ageSec`, `maxAgeSec` and `stale`.
- A non-zero exit, a timeout, empty output or non-JSON output returns an MCP **error result** (`isError: true`).
  The error body is JSON: `{"ok":false,"error":...,"reason":...,"exitCode":...,"stderr":...,"stdout":...}`.
  Exit 10 (partial data) is also an error result. The partial envelope is in `stdout`.
- Each call has a timeout (`WODEN_MCP_TIMEOUT`, default 90 s). Logs go to stderr only.

## Tools

| Tool | Runs / reads | Arguments |
|---|---|---|
| `portfolio_state` | reads `workspace/state/portfolio_state.json` (no E*TRADE call). `stale` after 15 min | none |
| `macro` | `woden-data macro` | none |
| `quote` | `woden-data quote` | `symbols` (1-25) |
| `company_news` | `woden-data company-news SYM` | `symbol`, `days` 1-30, `limit` 1-200 |
| `sec_filings` | `woden-data sec-filings` (never `--store-db`, never `--workspace`) | `symbols`, `days` 1-90, `form4_codes` |
| `econ_calendar` | `woden-data econ-calendar` | `from`, `to` (YYYY-MM-DD) |
| `bottom_pack` | `woden-data bottom-pack` (never `--record`, `--force-record`, `--refresh-breadth`, `--db`) | none |
| `brief` | reads `workspace/state/brief.md`. `stale` after 24 h | none |
| `register_active` | `memory_register.py list-active --json` | `sym` |

`bottom_pack` takes 4 s with a warm cache and 10 s with an empty one. Exit 10 (a partial row set) is NOT an error: the body has `ok: false`, `error: partial_data`, `missing`, `warnings`, and the rows that worked.

Arguments are checked before any command starts. Symbols match `^[A-Za-z][A-Za-z0-9.\-]{0,9}$`. A flag cannot get through.
Unknown arguments are an error. Commands run without a shell.

## No order code

- No tool places, previews, cancels or logs in. No tool writes a file.
- `src/woden_mcp` imports nothing from `woden_etrade`. `tests/mcp/test_woden_mcp.py` checks this by AST
  (any `woden_etrade` import, any `orders`/`previews`/`login`/`oauth`/`api` module, any dynamic import fails the test)
  and by import (`sys.modules` holds no `woden_etrade*` after `import woden_mcp.server`).
- Settings: `WODEN_WORKSPACE` (default the Woden profile workspace), `WODEN_SCRIPTS`, `WODEN_MCP_TIMEOUT`.

## Run and test

```
python -m woden_mcp.server            # or the console script: woden-mcp
python -m pytest tests/mcp            # 20 tests, offline
hermes mcp test woden                 # exit 0 = connected, 1 = failed, 3 = not in config
```

To test worktree code, set `PYTHONPATH=<worktree>/src` (the main venv install points at the main repo).
`pyproject.toml` has the `woden-mcp` console script and `woden_mcp` in `module-name`. The main venv gets the `.exe`
after a reinstall at merge.

## BM hand-off (Hermes config)

Add to `config.yaml` (bot-master edits; the lane does not):

```yaml
mcp_servers:
  woden:
    command: "C:/Users/you/Documents/dev/code/woden-tools/.venv/Scripts/woden-mcp.exe"
    lazy: true
    timeout: 120
    connect_timeout: 30
    idle_timeout_seconds: 1800
    supports_parallel_tool_calls: true
    tools:
      include: [portfolio_state, macro, quote, company_news, sec_filings, econ_calendar, bottom_pack, brief, register_active]
      resources: false
      prompts: false
```

- Do not set `PYTHONPATH`. The Hermes stdio client does not pass the shell environment, and the `.exe` needs none.
- `WODEN_DATA_SEC_CONTACT` is read from `woden-tools/var/woden-data.json`. No `env` entry is needed.
- Job health: run `hermes mcp test woden`. Exit 0 = OK. Any other exit = alert.
- Prompt line (exact): `Use the woden MCP tools first; on an MCP error use the CLI.`
- Fallback: every tool maps to a CLI command (table above). If the server crashes, the CLI works with no change.

## First-call failure `NoneType ... call_tool` (lane scG, 2026-11-09)

**Symptom:** `mcp__woden__quote` failed once with `'NoneType' object has no attribute 'call_tool'` (agent.log 2026-11-08 23:43:18, 0.35 s).

**Cause: the Hermes client, not this server.**

- The server idle-recycled at 23:25:36 (`idle_timeout_seconds: 1800`). The failing turn then sent `quote` and `register_active` in parallel.
- Each parallel caller finds the recycled server and runs its own wake (`mcp_tool_discovery.py` `_request_lazy_reconnect`, `_wake`: `_ready.clear()` then `_reconnect_event.set()`).
- The first wake builds a session. A later wake hits that live session and tears it down. The call then reads `server.session` as `None` (`mcp_tool_handlers.py` `_call_tool_racing_stdio_death`, `server.session.call_tool`).
- It is not the `lazy: true` first connect. That path is single-flight (`_server_connecting`).

**Proof:**

- Server alone: `initialize` + `tools/call quote` sent in one write, no `tools/list`. The `initialize` reply came in 0.08 s and the quote result in 1.35 s. Test: `tests/mcp/test_scG_first_call.py`.
- Hermes client with this unchanged server, scratch `HERMES_HOME`, `idle_timeout_seconds: 2`, 2 to 4 parallel calls after each idle recycle: 9 of 24 calls failed with the exact error. Failing calls return in 0.12 to 0.23 s. The same run with `idle_timeout_seconds` removed: 0 of 28 failed.
- Repro scripts: `C:/Users/you/.claude/lanes/briefs/woden-rebuild-main/scG.hermes_repro.py` and `scG.hermes_repro_noidle.py`. Run them with a Hermes venv python (`python -E script.py <idle seconds>`).

**Server side:** no fix needed. The server answers `initialize` in about 0.1 s and loads no data or trade code at start (tested).

**Workaround (bot-master):** in the `woden` block of `config.yaml`, remove `idle_timeout_seconds: 1800`. Without a recycle there is no wake race. The server is a small idle stdlib process. `lazy: true` can stay.

**Client fix (Hermes code, optional):** make the wake single-flight. In `_request_lazy_reconnect`, skip `_wake` when `server.session is not None` or `server._reconnect_event.is_set()`.
A caller that arrives late then waits for the session and does not tear it down.
