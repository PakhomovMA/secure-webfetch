"""One real stdio MCP round trip and one policy denial."""

import asyncio
import os
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .contract import ERROR_MESSAGES


def server():
    root = Path(__file__).resolve().parents[1]
    env = {
        k: os.environ[k]
        for k in (
            "PATH",
            "UV_PROJECT_ENVIRONMENT",
            "DMZ_PORT",
            "DMZ_CONFIG_DIR",
            "DMZ_LAZY",
            "DMZ_BROKER_SOCKET",
        )
        if k in os.environ
    }
    return StdioServerParameters(command=str(root / "scripts/mcp"), env=env)


async def main():
    async with stdio_client(server()) as (reader, writer), ClientSession(reader, writer) as client:
        await client.initialize()
        assert [t.name for t in (await client.list_tools()).tools] == ["secure_fetch"]
        result = await client.call_tool("secure_fetch", {"url": "https://docs.fixture.test/guide"})
        doc = result.structuredContent
        assert (
            doc
            and doc.get("trust_level") == "untrusted_external_content"
            and "rolls back" in doc["content"]
        ), result
        failure = await client.call_tool("secure_fetch", {"url": "https://unlisted.fixture.test/"})
        error = failure.structuredContent
        assert failure.isError and error["code"] == "DENIED_HOST"
        assert error["status"] == "error" and error["message"] == ERROR_MESSAGES["DENIED_HOST"]
        print("MCP retrieved the fixture and denied the unlisted host.")


async def check_public(url):
    async with stdio_client(server()) as streams, ClientSession(*streams) as client:
        await client.initialize()
        denied_url = "https://unlisted.fixture.test/"
        denial = await client.call_tool("secure_fetch", {"url": denied_url})
        if not denial.isError or denial.structuredContent.get("code") != "DENIED_HOST":
            raise RuntimeError("expected DENIED_HOST on the control URL")
        for attempt in range(4):
            result = await client.call_tool("secure_fetch", {"url": url, "max_chars": 500})
            doc = result.structuredContent or {}
            if doc.get("trust_level") == "untrusted_external_content" and doc.get("content"):
                print(f"MCP verified {doc['final_url']} and returned DENIED_HOST for the control URL.")
                return
            if attempt < 3 and doc.get("code") in {"FETCH_ERROR", "POLICY_UNAVAILABLE"}:
                await asyncio.sleep(1)
                continue
            raise RuntimeError(f"approved URL returned {doc.get('code', 'INVALID_RESPONSE')}. "
                               "Check proxy access, TLS chain and document limits.")


if __name__ == "__main__":
    asyncio.run(main())
