import argparse
import hashlib
import json
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml


# ---------------------------------------------------------------------------
# Tool Contracts — every tool must declare its security surface
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ToolContract:
    """Immutable contract a tool must satisfy before execution."""
    name: str
    input_schema: dict
    risk_level: int          # 0 = safe, 1 = low, 2 = medium, 3 = high
    requires_sentinel: bool  # must pass through Security Sentinel
    description: str = ""


TOOL_REGISTRY: dict[str, ToolContract] = {
    "ping": ToolContract(
        name="ping",
        input_schema={},
        risk_level=0,
        requires_sentinel=False,
        description="Return a heartbeat response.",
    ),
    "add": ToolContract(
        name="add",
        input_schema={"a": "float", "b": "float"},
        risk_level=0,
        requires_sentinel=False,
        description="Add two numbers.",
    ),
    "filesystem_write": ToolContract(
        name="filesystem_write",
        input_schema={"target": "str", "content": "str"},
        risk_level=1,
        requires_sentinel=True,
        description="Create a new text file at target path. Only create, no overwrite.",
    ),
    "filesystem_append": ToolContract(
        name="filesystem_append",
        input_schema={"target": "str", "content": "str"},
        risk_level=1,
        requires_sentinel=True,
        description="Append content to an existing safe file.",
    ),
    "filesystem_overwrite": ToolContract(
        name="filesystem_overwrite",
        input_schema={"target": "str", "content": "str"},
        risk_level=2,
        requires_sentinel=True,
        description="Overwrite an existing file. Semi-irreversible — always requires approval.",
    ),
    "filesystem_read": ToolContract(
        name="filesystem_read",
        input_schema={"target": "str"},
        risk_level=1,
        requires_sentinel=True,
        description="Read contents of a text file. Governed to prevent credential leaks.",
    ),
}


# ---------------------------------------------------------------------------
# Result Contract — standardised tool output
# ---------------------------------------------------------------------------

@dataclass
class ToolResult:
    """Every tool invocation returns this envelope."""
    status: str          # "ok" | "failed" | "timeout" | "denied"
    data: Any = None
    reason: str = ""
    trace_id: str = ""
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()
        if not self.trace_id:
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
            self.trace_id = f"trace-{ts}-{uuid.uuid4().hex[:12]}"

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Agent Identity Registry
# ---------------------------------------------------------------------------

@dataclass
class AgentRecord:
    agent_id: str
    registered_at: str
    trusted: bool = True
    active: bool = True


class AgentRegistry:
    """In-memory agent registry.  Tracks who is registered, trusted, active."""

    def __init__(self) -> None:
        self._agents: dict[str, AgentRecord] = {}

    def register(self, agent_id: str, trusted: bool = True) -> AgentRecord:
        rec = AgentRecord(
            agent_id=agent_id,
            registered_at=datetime.now(timezone.utc).isoformat(),
            trusted=trusted,
        )
        self._agents[agent_id] = rec
        return rec

    def unregister(self, agent_id: str) -> bool:
        if agent_id in self._agents:
            self._agents[agent_id].active = False
            return True
        return False

    def get(self, agent_id: str) -> AgentRecord | None:
        return self._agents.get(agent_id)

    def is_trusted(self, agent_id: str) -> bool:
        rec = self._agents.get(agent_id)
        return bool(rec and rec.trusted and rec.active)

    def list_active(self) -> list[AgentRecord]:
        return [r for r in self._agents.values() if r.active]

    def list_all(self) -> list[AgentRecord]:
        return list(self._agents.values())


# ---------------------------------------------------------------------------
# Backpressure Queue (design scaffold — ready for production use)
# ---------------------------------------------------------------------------

class RequestQueue:
    """Bounded deque that rejects when full (backpressure)."""

    def __init__(self, max_size: int = 256) -> None:
        self._q: deque = deque(maxlen=max_size)
        self._max = max_size

    def enqueue(self, item: dict) -> ToolResult:
        if len(self._q) >= self._max:
            return ToolResult(status="denied", reason="backpressure: queue full")
        self._q.append(item)
        return ToolResult(status="ok", data={"queue_depth": len(self._q)})

    def dequeue(self) -> dict | None:
        return self._q.popleft() if self._q else None

    @property
    def depth(self) -> int:
        return len(self._q)


DEFAULT_SERVER = {
    "name": "V.A.L MCP server",
    "host": "127.0.0.1",
    "port": 8000,
    "debug": True,
    "transport": "stdio",
}


def load_config(config_path: str) -> dict[str, Any]:
    path = Path(config_path)
    if not path.exists():
        return {"server": dict(DEFAULT_SERVER)}

    with path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}

    server = dict(DEFAULT_SERVER)
    server.update(data.get("server", {}))
    data["server"] = server

    return data


def create_mcp_server(config: dict[str, Any]):
    from mcp.server.fastmcp import FastMCP

    server = config.get("server", {})
    mcp = FastMCP(name=server.get("name", DEFAULT_SERVER["name"]))

    # Shared registry + queue singletons
    agent_registry = AgentRegistry()
    request_queue = RequestQueue(max_size=256)

    # Pre-register known ANDIE agents
    for aid in ("task_agent", "memory_agent", "planning_agent",
                "code_agent", "security_agent", "orchestrator"):
        agent_registry.register(aid, trusted=True)

    @mcp.tool()
    def ping() -> str:
        """Return a heartbeat response from the server."""
        result = ToolResult(status="ok", data="pong")
        return json.dumps(result.to_dict())

    @mcp.tool()
    def add(a: float, b: float) -> str:
        """Add two numbers and return their sum."""
        try:
            result = ToolResult(status="ok", data=a + b)
        except Exception as exc:
            result = ToolResult(status="failed", reason=str(exc))
        return json.dumps(result.to_dict())

    @mcp.tool()
    def get_tool_contract(tool_name: str) -> str:
        """Return the security contract for a registered tool."""
        contract = TOOL_REGISTRY.get(tool_name)
        if not contract:
            return json.dumps(ToolResult(status="failed", reason=f"Unknown tool: {tool_name}").to_dict())
        return json.dumps(ToolResult(status="ok", data=asdict(contract)).to_dict())

    @mcp.tool()
    def register_agent(agent_id: str) -> str:
        """Register a new agent with the MCP server."""
        rec = agent_registry.register(agent_id)
        return json.dumps(ToolResult(status="ok", data=asdict(rec)).to_dict())

    @mcp.tool()
    def list_agents() -> str:
        """List all registered agents."""
        agents = [asdict(r) for r in agent_registry.list_all()]
        return json.dumps(ToolResult(status="ok", data=agents).to_dict())

    # ------------------------------------------------------------------
    # filesystem_write — first real governed tool
    # ------------------------------------------------------------------

    # Root directory where governed writes land (relative to cwd)
    _SANDBOX_ROOT = Path("sandbox")

    # --- Filesystem write contract constants (v1) ---
    _MAX_CONTENT_BYTES = 51200  # 50 KB

    _TRUST_TIER_MAP = {
        "notes": 1, "logs": 1, "sandbox": 1,
        "configs": 2, "repos": 2, "production": 2, "memory_exports": 2,
        "credentials": 3, "system": 3, "audit": 3,
    }

    def _resolve_target(target: str) -> tuple[str, str]:
        """V.A.L path resolution: relative logical path -> safe absolute path.
        Returns (resolved_path_str, error_or_empty).
        """
        if target.startswith("/") or target.startswith("\\"):
            return "", "Absolute path rejected: only relative logical paths allowed"
        if len(target) >= 2 and target[1] == ":" and target[0].isalpha():
            return "", "Windows drive path rejected: only relative logical paths allowed"
        if ".." in target:
            return "", "Path traversal rejected"
        resolved = (_SANDBOX_ROOT / target).resolve()
        try:
            resolved.relative_to(_SANDBOX_ROOT.resolve())
        except ValueError:
            return "", "Resolved path escapes sandbox"
        return str(resolved), ""

    def _path_trust_tier(target: str) -> int:
        """Assign trust tier based on the top-level directory."""
        normalized = target.replace("\\", "/").lstrip("./")
        top_dir = normalized.split("/")[0].lower()
        return _TRUST_TIER_MAP.get(top_dir, 2)

    def _sentinel_check(action: str, target: str, agent: str = "task_agent",
                        origin: str = "ANDIE",
                        resolved_path: str = "",
                        trust_required: int = 0) -> dict:
        """Build a Sentinel request and evaluate it in-process."""
        import sys
        import os
        sentinel_dir = os.environ.get("SENTINEL_PATH", str(Path(__file__).resolve().parents[4] / "security_sentinel"))
        if sentinel_dir not in sys.path:
            sys.path.insert(0, sentinel_dir)
        from sentinel_core import SecuritySentinel  # type: ignore
        sentinel = SecuritySentinel()
        decision = sentinel.validate_request({
            "origin": origin,
            "agent": agent,
            "action": action,
            "domain": "filesystem",
            "metadata": {
                "target": target,
                "resolved_path": resolved_path,
                "trust_required": trust_required,
            },
        })
        return decision.to_dict()

    @mcp.tool()
    def filesystem_write(target: str, content: str,
                         agent: str = "task_agent",
                         origin: str = "ANDIE") -> str:
        """Create a new text file.  Governed by Security Sentinel.

        Args:
            target: Relative path, e.g. "notes/ideas.txt"
            content: Text content to write
            agent: Identity of the requesting agent
            origin: Origin of the request (human / agent / ANDIE)
        """
        trace_id = f"trace-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:12]}"
        # --- V.A.L path resolution + trust assignment (contract v1) ---
        resolved_path, path_err = _resolve_target(target)
        if path_err:
            return json.dumps(ToolResult(
                status="denied", reason=path_err, trace_id=trace_id
            ).to_dict())
        if len(content.encode("utf-8")) > _MAX_CONTENT_BYTES:
            return json.dumps(ToolResult(
                status="denied",
                reason=f"Content exceeds {_MAX_CONTENT_BYTES} byte limit",
                trace_id=trace_id,
            ).to_dict())
        trust_required = _path_trust_tier(target)

        # --- Sentinel gate ---
        try:
            verdict = _sentinel_check("filesystem_write", target, agent, origin,
                                      resolved_path=resolved_path,
                                      trust_required=trust_required)
        except Exception as exc:
            return json.dumps(ToolResult(
                status="failed", reason=f"Sentinel unavailable: {exc}", trace_id=trace_id
            ).to_dict())

        if verdict["decision"] != "ALLOW":
            return json.dumps(ToolResult(
                status="denied",
                reason=verdict["reason"],
                data={"sentinel_decision": verdict["decision"],
                      "policy_rule": verdict.get("policy_rule", ""),
                      "policy_version": verdict.get("policy_version", "")},
                trace_id=trace_id,
            ).to_dict())

        # --- Actual write ---
        try:
            dest = _SANDBOX_ROOT / target
            dest.parent.mkdir(parents=True, exist_ok=True)
            if dest.exists():
                return json.dumps(ToolResult(
                    status="failed",
                    reason=f"File already exists (use filesystem_overwrite or filesystem_append): {target}",
                    trace_id=trace_id,
                ).to_dict())
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            dest.write_text(content, encoding="utf-8")
            return json.dumps(ToolResult(
                status="ok",
                data={"path": str(dest),
                      "bytes_written": len(content.encode("utf-8")),
                      "content_hash": content_hash},
                trace_id=trace_id,
            ).to_dict())
        except Exception as exc:
            return json.dumps(ToolResult(
                status="failed", reason=str(exc), trace_id=trace_id
            ).to_dict())

    @mcp.tool()
    def filesystem_append(target: str, content: str,
                          agent: str = "task_agent",
                          origin: str = "ANDIE") -> str:
        """Append content to an existing text file.  Governed by Security Sentinel.

        Args:
            target: Relative path, e.g. "notes/ideas.txt"
            content: Text content to append
            agent: Identity of the requesting agent
            origin: Origin of the request (human / agent / ANDIE)
        """
        trace_id = f"trace-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:12]}"
        # --- V.A.L path resolution + trust assignment (contract v1) ---
        resolved_path, path_err = _resolve_target(target)
        if path_err:
            return json.dumps(ToolResult(
                status="denied", reason=path_err, trace_id=trace_id
            ).to_dict())
        if len(content.encode("utf-8")) > _MAX_CONTENT_BYTES:
            return json.dumps(ToolResult(
                status="denied",
                reason=f"Content exceeds {_MAX_CONTENT_BYTES} byte limit",
                trace_id=trace_id,
            ).to_dict())
        trust_required = _path_trust_tier(target)

        try:
            verdict = _sentinel_check("filesystem_append", target, agent, origin,
                                      resolved_path=resolved_path,
                                      trust_required=trust_required)
        except Exception as exc:
            return json.dumps(ToolResult(
                status="failed", reason=f"Sentinel unavailable: {exc}", trace_id=trace_id
            ).to_dict())

        if verdict["decision"] != "ALLOW":
            return json.dumps(ToolResult(
                status="denied",
                reason=verdict["reason"],
                data={"sentinel_decision": verdict["decision"],
                      "policy_rule": verdict.get("policy_rule", ""),
                      "policy_version": verdict.get("policy_version", "")},
                trace_id=trace_id,
            ).to_dict())

        try:
            dest = _SANDBOX_ROOT / target
            if not dest.exists():
                return json.dumps(ToolResult(
                    status="failed",
                    reason=f"File does not exist (use filesystem_write): {target}",
                    trace_id=trace_id,
                ).to_dict())
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            with dest.open("a", encoding="utf-8") as fh:
                fh.write(content)
            return json.dumps(ToolResult(
                status="ok",
                data={"path": str(dest),
                      "bytes_appended": len(content.encode("utf-8")),
                      "content_hash": content_hash},
                trace_id=trace_id,
            ).to_dict())
        except Exception as exc:
            return json.dumps(ToolResult(
                status="failed", reason=str(exc), trace_id=trace_id
            ).to_dict())

    # ------------------------------------------------------------------
    # filesystem_overwrite — semi-irreversible, always requires approval
    # ------------------------------------------------------------------

    @mcp.tool()
    def filesystem_overwrite(target: str, content: str,
                             agent: str = "task_agent",
                             origin: str = "ANDIE") -> str:
        """Overwrite an existing text file.  Always PAUSE-gated by Sentinel.

        Args:
            target: Relative path, e.g. "notes/ideas.txt"
            content: New text content that replaces the file
            agent: Identity of the requesting agent
            origin: Origin of the request
        """
        trace_id = f"trace-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:12]}"
        # --- V.A.L path resolution + trust assignment (contract v1) ---
        resolved_path, path_err = _resolve_target(target)
        if path_err:
            return json.dumps(ToolResult(
                status="denied", reason=path_err, trace_id=trace_id
            ).to_dict())
        if len(content.encode("utf-8")) > _MAX_CONTENT_BYTES:
            return json.dumps(ToolResult(
                status="denied",
                reason=f"Content exceeds {_MAX_CONTENT_BYTES} byte limit",
                trace_id=trace_id,
            ).to_dict())
        trust_required = _path_trust_tier(target)

        try:
            verdict = _sentinel_check("filesystem_overwrite", target, agent, origin,
                                      resolved_path=resolved_path,
                                      trust_required=trust_required)
        except Exception as exc:
            return json.dumps(ToolResult(
                status="failed", reason=f"Sentinel unavailable: {exc}", trace_id=trace_id
            ).to_dict())

        if verdict["decision"] != "ALLOW":
            return json.dumps(ToolResult(
                status="denied",
                reason=verdict["reason"],
                data={"sentinel_decision": verdict["decision"],
                      "policy_rule": verdict.get("policy_rule", ""),
                      "policy_version": verdict.get("policy_version", "")},
                trace_id=trace_id,
            ).to_dict())

        try:
            dest = _SANDBOX_ROOT / target
            if not dest.exists():
                return json.dumps(ToolResult(
                    status="failed",
                    reason=f"File does not exist (use filesystem_write to create): {target}",
                    trace_id=trace_id,
                ).to_dict())
            content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            dest.write_text(content, encoding="utf-8")
            return json.dumps(ToolResult(
                status="ok",
                data={"path": str(dest),
                      "bytes_written": len(content.encode("utf-8")),
                      "content_hash": content_hash,
                      "mode": "overwrite"},
                trace_id=trace_id,
            ).to_dict())
        except Exception as exc:
            return json.dumps(ToolResult(
                status="failed", reason=str(exc), trace_id=trace_id
            ).to_dict())

    # ------------------------------------------------------------------
    # filesystem_read — governed to prevent credential/secret leaks
    # ------------------------------------------------------------------

    @mcp.tool()
    def filesystem_read(target: str,
                        agent: str = "task_agent",
                        origin: str = "ANDIE") -> str:
        """Read the contents of a text file.  Governed by Security Sentinel.

        Reads are more dangerous than writes — they can leak secrets
        without leaving artifacts.

        Args:
            target: Relative path, e.g. "notes/ideas.txt"
            agent: Identity of the requesting agent
            origin: Origin of the request
        """
        trace_id = f"trace-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:12]}"
        # --- V.A.L path resolution + trust assignment (contract v1) ---
        resolved_path, path_err = _resolve_target(target)
        if path_err:
            return json.dumps(ToolResult(
                status="denied", reason=path_err, trace_id=trace_id
            ).to_dict())
        trust_required = _path_trust_tier(target)

        try:
            verdict = _sentinel_check("filesystem_read", target, agent, origin,
                                      resolved_path=resolved_path,
                                      trust_required=trust_required)
        except Exception as exc:
            return json.dumps(ToolResult(
                status="failed", reason=f"Sentinel unavailable: {exc}", trace_id=trace_id
            ).to_dict())

        if verdict["decision"] != "ALLOW":
            return json.dumps(ToolResult(
                status="denied",
                reason=verdict["reason"],
                data={"sentinel_decision": verdict["decision"],
                      "policy_rule": verdict.get("policy_rule", ""),
                      "policy_version": verdict.get("policy_version", "")},
                trace_id=trace_id,
            ).to_dict())

        try:
            dest = _SANDBOX_ROOT / target
            if not dest.exists():
                return json.dumps(ToolResult(
                    status="failed",
                    reason=f"File does not exist: {target}",
                    trace_id=trace_id,
                ).to_dict())
            text = dest.read_text(encoding="utf-8")
            content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            return json.dumps(ToolResult(
                status="ok",
                data={"path": str(dest),
                      "content": text,
                      "bytes_read": len(text.encode("utf-8")),
                      "content_hash": content_hash},
                trace_id=trace_id,
            ).to_dict())
        except Exception as exc:
            return json.dumps(ToolResult(
                status="failed", reason=str(exc), trace_id=trace_id
            ).to_dict())

    @mcp.resource("server://info")
    def server_info() -> str:
        """Expose server metadata as a JSON string."""
        return json.dumps(
            {
                "name": server.get("name", DEFAULT_SERVER["name"]),
                "host": server.get("host", DEFAULT_SERVER["host"]),
                "port": server.get("port", DEFAULT_SERVER["port"]),
                "debug": server.get("debug", DEFAULT_SERVER["debug"]),
            },
            indent=2,
        )

    @mcp.prompt()
    def summarize(topic: str, audience: str = "engineers") -> str:
        """Build a reusable summarization prompt for a downstream LLM."""
        return (
            f"Write a concise summary about '{topic}' for {audience}. "
            "Use 3 bullet points and include one actionable next step."
        )

    return mcp


def run_server(config: dict[str, Any], transport: str) -> None:
    server = config.get("server", {})
    name = server.get("name", DEFAULT_SERVER["name"])
    host = server.get("host", DEFAULT_SERVER["host"])
    port = server.get("port", DEFAULT_SERVER["port"])
    debug = server.get("debug", DEFAULT_SERVER["debug"])

    print(f"Starting {name} on {host}:{port} (debug={debug}, transport={transport})")
    mcp = create_mcp_server(config)
    mcp.run(transport=transport)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the MCP development server")
    parser.add_argument(
        "--config",
        default="config/development.yaml",
        help="Path to YAML configuration file",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse"],
        help="Override the transport set in configuration",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print effective configuration without starting the server",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    config = load_config(args.config)
    transport = args.transport or config["server"].get("transport", "stdio")

    if args.dry_run:
        print("Resolved server configuration:")
        print(json.dumps(config["server"], indent=2))
        print(f"Selected transport: {transport}")
        return 0

    run_server(config, transport=transport)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
