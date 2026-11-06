"""woden-mcp: a read-only MCP server (stdio, standard library only) for the Woden bot.

It holds a short whitelist of read tools. It has no trade, write or login tool.
`tests/mcp/test_woden_mcp.py` fails if any module here imports `woden_etrade` or any trade or login code.
"""

__version__ = "0.1.0"
