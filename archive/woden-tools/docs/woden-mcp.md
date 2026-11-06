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
python -m pytest tests/mcp            # 16 tests, offline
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
