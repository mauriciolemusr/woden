# Woden Project - Orchestrated by Holocron

## Agent Orchestration

This project uses **Holocron** for multi-agent orchestration. When spawning agents or coordinating parallel work:

**ALWAYS use Holocron MCP tools instead of the built-in Task tool:**

- `mcp__holocron__spawn_agent` - Spawn a new Claude terminal
- `mcp__holocron__wait_for_idle` - Wait for a single agent to complete
- `mcp__holocron__wait_for_all_idle` - Wait for multiple agents to complete
- `mcp__holocron__list_agents` - List active terminals
- `mcp__holocron__send_to_agent` - Send messages to an agent
- `mcp__holocron__get_agent_output` - Get agent output
- `mcp__holocron__stop_agent` - Stop an agent

**Workflow pattern:**
```
# Spawn agents in parallel
t1 = spawn_agent(name="Worker1", task="Do task A", cwd="~/Documents/woden")
t2 = spawn_agent(name="Worker2", task="Do task B", cwd="~/Documents/woden")

# Wait for all to complete
results = wait_for_all_idle([t1["terminal_id"], t2["terminal_id"]])
```

**Important:** Do NOT use the `Task` tool with `subagent_type` for this project. Use Holocron MCP tools instead.

## Memory System

Use Holocron memory tools to persist decisions and context:
- `mcp__holocron__write_memory` - Store decisions/patterns
- `mcp__holocron__read_memory` - Retrieve stored context
- `mcp__holocron__search_memory` - Search memory entries
