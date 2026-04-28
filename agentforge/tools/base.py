"""Abstract base class for tools and tool registry."""

import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from ..models import ToolResult

logger = logging.getLogger(__name__)


class Tool(ABC):
    name: str = ""
    description: str = ""
    parameters: Dict[str, Any] = {}

    @abstractmethod
    async def execute(self, **kwargs) -> ToolResult:
        ...

    def to_schema(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
        }

    def validate_path(self, path: str, project_root: str) -> str:
        import os
        resolved = os.path.realpath(os.path.join(project_root, path))
        root_resolved = os.path.realpath(project_root)
        if not resolved.startswith(root_resolved):
            raise ValueError(f"Path traversal blocked: {path}")
        return resolved


class ToolRegistry:
    def __init__(self):
        self._tools: Dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> Optional[Tool]:
        return self._tools.get(name)

    def get_all(self) -> Dict[str, Tool]:
        return dict(self._tools)

    def get_schemas(self, tool_names: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        if tool_names:
            return [self._tools[n].to_schema() for n in tool_names if n in self._tools]
        return [t.to_schema() for t in self._tools.values()]

    def has_tool(self, name: str) -> bool:
        return name in self._tools

    def list_tools(self) -> List[str]:
        return list(self._tools.keys())

    async def execute_tool(self, name: str, arguments: Dict[str, Any]) -> ToolResult:
        tool = self._tools.get(name)
        if not tool:
            return ToolResult(
                tool_name=name,
                success=False,
                error=f"Tool '{name}' not found. Available: {self.list_tools()}",
            )
        try:
            return await tool.execute(**arguments)
        except Exception as e:
            logger.error(f"Tool '{name}' execution failed: {e}")
            return ToolResult(tool_name=name, success=False, error=str(e))