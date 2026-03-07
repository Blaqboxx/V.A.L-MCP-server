# V.A.L MCP server

Minimal Python MCP server using the official `mcp` SDK.

## Features

- MCP `tool`: `ping`
- MCP `tool`: `add(a, b)`
- MCP `resource`: `server://info`
- MCP `prompt`: `summarize(topic, audience)`
- YAML-based environment config (`config/development.yaml`, `config/production.yaml`)

## Current Implementation Status

Implemented now:

- `python main.py` entrypoint wrapper to `src/val_mcp_server/server.py`
- MCP server with `stdio`/`sse` transport selection
- Tool: `ping`
- Tool: `add(a, b)`
- Resource: `server://info`
- Prompt: `summarize(topic, audience)`
- Config loading and merge defaults

Planned (documented below, not implemented yet):

- REST API endpoints (`/health`, `/metrics`, `/agents`, etc.)
- Agent registry internals
- Sandbox and state-manager runtime services
- Observability endpoints and tracing pipeline

## Planned API Endpoints

The endpoints below are target design and are not currently active in this repository.

| Endpoint | Method | Description |
| --- | --- | --- |
| `/health` | GET | Health check |
| `/metrics` | GET | Prometheus metrics |
| `/agents` | GET | List agents |
| `/agents/register` | POST | Register new agent |
| `/agents/{id}` | GET | Get agent info |
| `/agents/{id}/unregister` | POST | Unregister agent |
| `/messages/send` | POST | Send message |
| `/messages/batch` | POST | Send batch messages |
| `/state/{key}` | GET/POST/DELETE | State operations |
| `/sandbox/execute` | POST | Execute in sandbox |

## Component Details (Planned Design)

### 1. Agent Registry

**Purpose**: Central directory for all agents in the system.

**Key Features**:

- **Capability Indexing**: Inverted index for O(1) capability lookups
- **Status Tracking**: Real-time agent status (IDLE, BUSY, OFFLINE, ERROR)
- **Health Monitoring**: Heartbeat tracking with automatic cleanup
- **Load Balancing Support**: Request counters for routing decisions

**Data Structure**:

```python
RegisteredAgent {
	agent_id: UUID
	config: AgentConfig
	status: Enum[IDLE, BUSY, OFFLINE, ERROR]
	capabilities: Set[String]
	metrics: {
		total_requests: int
		failed_requests: int
		success_rate: float
	}
	last_heartbeat: datetime
}
```

### Sandbox Execution Example

```python
result = await server.sandbox.execute(
	code="print('Hello from sandbox')",
	agent_id="agent-123",
	timeout=30
)
# Returns: stdout, stderr, exit_code, artifacts
```

### State Management Example

```python
# Set state with TTL
await server.state_manager.set(
	key="session:123",
	value={"user": "alice", "data": [...]},
	namespace="sessions",
	ttl=3600  # 1 hour
)

# Subscribe to changes
await server.state_manager.subscribe(
	namespace="sessions",
	key_pattern="session:*",
	callback=on_session_change
)
```

### Runtime Checks

The curl checks below require the planned REST API layer and are not currently active.

```bash
# Server health
curl http://localhost:8000/health

# Metrics
curl http://localhost:8000/metrics

# Agent status
curl http://localhost:8000/agents
```

### Debug and Tracing

Unix/macOS shell:

```bash
# Enable debug logging
PYTHONPATH=src MCP_LOG_LEVEL=DEBUG python -m val_mcp_server.server

# Enable tracing
PYTHONPATH=src MCP_ENABLE_TRACING=true python -m val_mcp_server.server
```

PowerShell:

```powershell
# Enable debug logging
$env:PYTHONPATH = "src"; $env:MCP_LOG_LEVEL = "DEBUG"; python -m val_mcp_server.server

# Enable tracing
$env:PYTHONPATH = "src"; $env:MCP_ENABLE_TRACING = "true"; python -m val_mcp_server.server
```

## Setup

```bash
pip install -r requirements.txt
```

## Run

Run development server (starts MCP server and stays running):

```bash
python main.py
```

Run with custom config:

```bash
python main.py --config config/production.yaml
```

Optional dry-run (validate config without starting server):

```bash
python main.py --dry-run
python main.py --config config/production.yaml --dry-run
```

Override transport explicitly:

```bash
python main.py --transport stdio
```

## Test

```bash
pytest tests/ -v
```

## Example client

```bash
python example_usage.py
```

The example client runs `main.py` in `--dry-run` mode to validate effective configuration output.
