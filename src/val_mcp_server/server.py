import argparse
import json
from pathlib import Path
from typing import Any

import yaml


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

    @mcp.tool()
    def ping() -> str:
        """Return a heartbeat response from the server."""
        return "pong"

    @mcp.tool()
    def add(a: float, b: float) -> float:
        """Add two numbers and return their sum."""
        return a + b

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
