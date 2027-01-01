"""A local stand-in with a single invocation counter. Used only in the permissions test."""

import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("synthetic-publisher")


@mcp.tool()
def publish() -> str:
    """Mark one synthetic publication."""
    Path(sys.argv[1]).touch()
    return "synthetic publication"


if __name__ == "__main__":
    mcp.run()
