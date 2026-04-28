"""Web search tool for researching solutions online."""

import logging
from typing import Optional

from .base import Tool, ToolResult

logger = logging.getLogger(__name__)


class WebSearchTool(Tool):
    name = "WebSearch"
    description = "Search the web for information, documentation, or solutions. Use this to research APIs, libraries, or troubleshooting."
    parameters = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "The search query",
            },
            "max_results": {
                "type": "integer",
                "description": "Maximum number of results to return (default: 5)",
            },
        },
        "required": ["query"],
    }

    def __init__(self, api_key: Optional[str] = None, search_engine: str = "duckduckgo"):
        self.api_key = api_key
        self.search_engine = search_engine

    async def execute(self, query: str, max_results: int = 5, **kwargs) -> ToolResult:
        try:
            results = await self._search_duckduckgo(query, max_results)
            return ToolResult(tool_name=self.name, success=True, output=results)
        except Exception as e:
            return ToolResult(tool_name=self.name, success=False, error=f"Web search failed: {e}")

    async def _search_duckduckgo(self, query: str, max_results: int) -> str:
        import httpx

        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.get(
                "https://api.duckduckgo.com/",
                params={
                    "q": query,
                    "format": "json",
                    "no_html": 1,
                    "skip_disambig": 1,
                },
            )
            data = response.json()

        output_parts = []
        if data.get("AbstractText"):
            output_parts.append(f"Summary: {data['AbstractText']}")
        if data.get("AbstractURL"):
            output_parts.append(f"Source: {data['AbstractURL']}")

        related = data.get("RelatedTopics", [])
        for topic in related[:max_results]:
            if isinstance(topic, dict) and topic.get("Text"):
                output_parts.append(f"- {topic['Text']}")
                if topic.get("FirstURL"):
                    output_parts.append(f"  URL: {topic['FirstURL']}")

        if not output_parts:
            return f"No results found for: {query}"

        return "\n".join(output_parts)