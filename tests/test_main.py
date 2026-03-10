from val_mcp_server.server import create_mcp_server, load_config


def test_load_config_defaults_when_missing_file() -> None:
    config = load_config("config/does-not-exist.yaml")
    assert config["server"]["name"] == "V.A.L MCP server"


def test_load_config_reads_yaml_file() -> None:
    config = load_config("config/production.yaml")
    assert config["server"]["name"] == "V.A.L MCP server"
    assert config["server"]["port"] == 8080


def test_load_config_applies_default_transport() -> None:
    config = load_config("config/does-not-exist.yaml")
    assert config["server"]["transport"] == "stdio"


def test_create_mcp_server_returns_instance() -> None:
    config = load_config("config/development.yaml")
    server = create_mcp_server(config)
    assert server is not None
