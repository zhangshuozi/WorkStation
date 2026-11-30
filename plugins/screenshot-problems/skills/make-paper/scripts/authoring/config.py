import os
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2] / "assets"
DATA_DIR = Path(tempfile.gettempdir()) / "screenshot-problems"
OJ_DOMAIN = "system"
OJ_MCP_URL = os.environ.get("OJ_MCP_URL") or "http://127.0.0.1:8787/mcp"
