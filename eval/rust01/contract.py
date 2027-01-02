"""Generate the Rust server's embedded contract from the trusted Python implementation."""

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))
from research.contract import MESSAGES
from research.mcp import ResearchMCP

if __name__ == "__main__":
    [tool] = asyncio.run(ResearchMCP("Research").list_tools())
    print(
        json.dumps(
            {
                "tool": tool.model_dump(mode="json", exclude_none=True, by_alias=True),
                "messages": MESSAGES,
            },
            indent=2,
            ensure_ascii=False,
        )
    )
