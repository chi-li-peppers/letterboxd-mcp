from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

EXPECTED_TOOLS = {
    "get_recent_activity",
    "get_watchlist",
    "filter_watchlist",
    "analyze_taste",
    "compare_watchlists",
    "export_recommendations_csv",
}


def _payload(result) -> dict:
    structured = getattr(result, "structuredContent", None)
    if structured:
        return structured.get("result", structured) if isinstance(structured, dict) else structured
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_stdio_client_discovery_and_calls(tmp_path: Path, fixtures: Path) -> None:
    env = dict(os.environ)
    env.update(
        {
            "LETTERBOXD_EXPORT_PATH": str(fixtures),
            "LETTERBOXD_PROFILES": json.dumps({"friend": str(fixtures / "friend")}),
            "CACHE_DIR": str(tmp_path / "cache"),
            "LETTERBOXD_EXPORT_DIR": str(tmp_path / "out"),
        }
    )
    env.pop("TMDB_API_KEY", None)
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "letterboxd_mcp"], env=env
    )

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            tools = await session.list_tools()
            assert {tool.name for tool in tools.tools} == EXPECTED_TOOLS

            watchlist = _payload(await session.call_tool("get_watchlist", {}))
            assert watchlist["success"] is True
            assert watchlist["data"]["count"] == 3

            export_tool = next(t for t in tools.tools if t.name == "export_recommendations_csv")
            schema = export_tool.input_schema
            item = schema["properties"]["movies"]["items"]
            if "$ref" in item:
                item = schema.get("$defs", {}).get(item["$ref"].rsplit("/", 1)[-1], item)
            assert {"Title", "Year", "tmdbID"} <= set(item.get("properties", {}))

            taste = _payload(await session.call_tool("analyze_taste", {}))
            assert taste["data"]["statistics"]["films"]["unique_films"] == 3

            comparison = _payload(
                await session.call_tool("compare_watchlists", {"user1": "default", "user2": "friend"})
            )
            assert comparison["data"]["counts"]["shared"] == 2

            missing = _payload(
                await session.call_tool("compare_watchlists", {"user1": "nobody", "user2": "friend"})
            )
            assert missing["success"] is False
            assert missing["error"]["code"] == "INVALID_PROFILE"

            exported = _payload(
                await session.call_tool(
                    "export_recommendations_csv",
                    {
                        "movies": [{"Title": "Heat", "Year": 1995, "tmdbID": 949}],
                        "output_path": "pick.csv",
                    },
                )
            )
            assert exported["success"] is True
            assert Path(exported["data"]["path"]).exists()
