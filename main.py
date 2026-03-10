from pathlib import Path
import sys

# Allow running the package entrypoint without requiring installation.
SRC = Path(__file__).resolve().parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from val_mcp_server.server import main


if __name__ == "__main__":
    raise SystemExit(main())
