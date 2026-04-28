"""Anthropic LLM provider."""

import json
import logging
import os
from typing import Any, AsyncIterator, Dict, List, Optional

from .base import LLMProvider
from ..models import LLMResponse

logger = logging.getLogger(__name__)


class AnthropicProvider(LLMProvider):
    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        default_model: str = "claude-3-5-sonnet-20241022",
    ):
        try:
            import anthropic
        except ImportError:
            raise ImportError("anthropic package required: pip install anthropic")

        self.client = anthropic.AsyncAnthropic(
            api_key=api_key or os.environ.get("ANTHROPIC_API_KEY"),
            base_url=base_url,
        )
        self.default_model = default_model

    def _convert_messages(self, messages: List[Dict[str, str]]) -> tuple:
        system = None
        converted = []
        for msg in messages:
            if msg["role"] == "system":
                system = msg["content"]
            else:
                converted.append({"role": msg["role"], "content": msg["content"]})
        return system, converted

    async def complete(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        model: Optional[str] = None,
    ) -> LLMResponse:
        model = model or self.default_model
        system, converted = self._convert_messages(messages)

        kwargs: Dict[str, Any] = {
            "model": model,
            "messages": converted,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = self.format_tools_for_provider(tools, "anthropic")

        response = await self.client.messages.create(**kwargs)

        content_text = ""
        tool_calls_parsed = []

        for block in response.content:
            if block.type == "text":
                content_text += block.text
            elif block.type == "tool_use":
                try:
                    args = block.input if isinstance(block.input, dict) else json.loads(block.input)
                except (json.JSONDecodeError, TypeError):
                    logger.warning("Malformed tool call arguments from Anthropic, using empty dict")
                    args = {}
                tool_calls_parsed.append({
                    "tool_name": block.name,
                    "arguments": args,
                })

        tokens = (response.usage.input_tokens + response.usage.output_tokens) if response.usage else 0

        return LLMResponse(
            content=content_text,
            tool_calls=tool_calls_parsed,
            finish_reason=response.stop_reason or "end_turn",
            tokens_used=tokens,
        )

    async def stream(
        self,
        messages: List[Dict[str, str]],
        tools: Optional[List[Dict[str, Any]]] = None,
        temperature: float = 0.3,
        max_tokens: int = 4096,
        model: Optional[str] = None,
    ) -> AsyncIterator[str]:
        model = model or self.default_model
        system, converted = self._convert_messages(messages)

        kwargs: Dict[str, Any] = {
            "model": model,
            "messages": converted,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "stream": True,
        }
        if system:
            kwargs["system"] = system

        async with self.client.messages.stream(**kwargs) as stream:
            async for text in stream.text_stream:
                yield text