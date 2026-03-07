import subprocess
import sys
from pathlib import Path


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    cmd = [
        sys.executable,
        "main.py",
        "--config",
        "config/production.yaml",
        "--dry-run",
    ]
    result = subprocess.run(cmd, cwd=root, check=True, capture_output=True, text=True)
    print("Example client validated MCP server configuration:")
    print(result.stdout.strip())
