# Decisions

Newest last.

| Date | Decision |
|---|---|
| 2026-12-13 | Clean rebuild from scratch, open source |
| 2026-12-13 | Build order: data, then AI research, then AI trading |
| 2026-12-13 | AI reads and researches; code does all math |
| 2026-12-13 | Preferences guide decisions; they are not hard rules that block trades |
| 2026-12-13 | One core service with a local API. The Telegram bot, the agents and the web app are clients |
| 2026-12-13 | Stack: Python + FastAPI, Postgres, SvelteKit (core changed to Rust on 2026-12-14) |
| 2026-12-13 | Web app modeled on Robinhood, but agentic and customizable. It opens in the browser |
| 2026-12-13 | One installer, or as close to one as possible |
| 2026-12-14 | The core has 11 parts (see [architecture](architecture.md)); research logic stays outside |
| 2026-12-14 | One process to start, split later if needed |
| 2026-12-14 | One scheduler. Job targets: a built-in function, an agent, or the Telegram bot |
| 2026-12-14 | Agent queue: team size and the number running at once are settings (default 3) |
| 2026-12-14 | Native install, lean; Rust only where a measurement shows the need |
| 2026-12-14 | Postgres + TimescaleDB from day one |
| 2026-12-14 | Trade approval through Telegram buttons |
| 2026-12-14 | No extra network or login layer; the server stays on the home network |
| 2026-12-14 | Each client has its own API key |
| 2026-12-14 | Price history: yfinance is the recommended source, with a warning about Yahoo's terms |
| 2026-12-14 | Core in **Rust** instead of Python: fast, tiny memory, ships as one binary. Svelte stays for the UI |
| 2026-12-14 | Breaking news: the X API (owner has a paid plan). Sentiment from X may come later |
