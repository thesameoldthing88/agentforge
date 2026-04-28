"""Abstract base class for LLM providers."""

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any, AsyncIterator, Dict, List, Optional

from ..models import LLMResponse, ToolCall

logger = logging.getLogger(__name__)


class LLMProvider(ABC):
    max_retries: int = 3
    retry_delay: float = 1.0
    retry_multiplier: float = 2.0

    @abstractmethod
    async def complete(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        model: Optional[str] = None,
    ) -> LLMResponse:
        ...

    @abstractmethod
    async def stream(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        model: Optional[str] = None,
    ) -> AsyncIterator[str]:
        ...

    async def complete_with_retry(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        model: Optional[str] = None,
    ) -> LLMResponse:
        delay = self.retry_delay
        last_error = None
        for attempt in range(self.max_retries):
            try:
                return await self.complete(messages, tools, temperature, max_tokens, model)
            except Exception as e:
                last_error = e
                logger.warning(f"LLM call failed (attempt {attempt + 1}/{self.max_retries}): {e}")
                if attempt < self.max_retries - 1:
                    await asyncio.sleep(delay)
                    delay *= self.retry_multiplier
        raise RuntimeError(f"LLM call failed after {self.max_retries} retries: {last_error}")

    @staticmethod
    def parse_tool_calls(raw_calls: List[Any], provider: str) -> List[ToolCall]:
        parsed = []
        for call in raw_calls:
            if provider == "openai":
                func = call.function
                parsed.append(ToolCall(
                    tool_name=func.name,
                    arguments=__import__("json").loads(func.arguments),
                ))
            elif provider == "anthropic":
                name = call.name
                args = {}
                for block in call.input:
                    if block.type == "tool_use_input":
                        args.update(__import__("json").loads(block.partial_json))
                parsed.append(ToolCall(tool_name=name, arguments=args))
        return parsed

    @staticmethod
    def format_tools_for_provider(
        tools: List[Dict[str, Any]], provider: str
    ) -> List[Dict[str, Any]]:
        if provider == "openai":
            formatted = []
            for tool in tools:
                formatted.append({
                    "type": "function",
                    "function": {
                        "name": tool["name"],
                        "description": tool.get("description", ""),
                        "parameters": tool.get("parameters", {}),
                    },
                })
            return formatted
        elif provider == "anthropic":
            return [
                {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "input_schema": tool.get("parameters", {}),
                }
                for tool in tools
            ]
        return tools