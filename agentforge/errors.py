"""Smart error handling with user-friendly messages and recovery guidance."""

import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)

ERROR_PATTERNS = {
    "openai_auth": {
        "patterns": ["AuthenticationError", "Invalid API Key", "Incorrect API key", "invalid_api_key", "401"],
        "message": "Your OpenAI API key is missing or invalid.",
        "recovery": "Set your API key: set OPENAI_API_KEY=your-key  |  Or run: agentforge setup",
    },
    "anthropic_auth": {
        "patterns": ["anthropic.authentication", "invalid x-api-key", "401"],
        "message": "Your Anthropic API key is missing or invalid.",
        "recovery": "Set your API key: set ANTHROPIC_API_KEY=your-key  |  Or run: agentforge setup",
    },
    "rate_limit": {
        "patterns": ["Rate limit", "rate_limit", "429", "Too Many Requests", "Resource has been exhausted"],
        "message": "API rate limit reached.",
        "recovery": "The system will auto-retry with backoff. If persistent, wait a few minutes or switch to a different model/provider.",
    },
    "model_not_found": {
        "patterns": ["model_not_found", "Model not found", "does not exist", "is not available"],
        "message": "The specified model was not found.",
        "recovery": "Check your model name in config. Common valid models: gpt-4o, gpt-4o-mini, claude-3-5-sonnet-20241022, llama3",
    },
    "network": {
        "patterns": ["ConnectionError", "TimeoutError", "Connection refused", "Name or service not known", "nodename nor servname"],
        "message": "Network connection failed.",
        "recovery": "Check your internet connection. If using Ollama, ensure it's running: ollama serve",
    },
    "ollama_not_running": {
        "patterns": ["Connection refused", "ollama", "localhost:11434"],
        "message": "Cannot connect to Ollama.",
        "recovery": "Start Ollama: ollama serve  |  Or install: https://ollama.ai",
    },
    "quota_exceeded": {
        "patterns": ["insufficient_quota", "quota", "billing", "exceeded"],
        "message": "API quota exceeded.",
        "recovery": "Check your billing dashboard. Consider switching to a different provider or model.",
    },
    "context_length": {
        "patterns": ["context_length_exceeded", "maximum context length", "too many tokens"],
        "message": "Conversation exceeded model context length.",
        "recovery": "The system will auto-summarize. If persistent, try a model with a larger context window (gpt-4o: 128k, claude: 200k).",
    },
}


def classify_error(error: Exception) -> Tuple[str, str, str]:
    error_str = f"{type(error).__name__}: {str(error)}"
    for key, info in ERROR_PATTERNS.items():
        for pattern in info["patterns"]:
            if pattern.lower() in error_str.lower():
                return info["message"], info["recovery"], key
    return f"Unexpected error: {error_str[:200]}", "Try running with --verbose for more details, or use agentforge setup to verify your configuration.", "unknown"


def format_user_error(error: Exception) -> str:
    message, recovery, _ = classify_error(error)
    return f"\n[red bold]ERROR:[/red bold] {message}\n[yellow]FIX:[/yellow] {recovery}"


def format_detailed_error(error: Exception) -> str:
    message, recovery, category = classify_error(error)
    return f"\n[red bold]ERROR ({category}):[/red bold] {message}\n[yellow]FIX:[/yellow] {recovery}\n[dim]Original: {error}[/dim]"


def validate_api_keys(config_dict: dict) -> List[str]:
    import os
    issues = []
    providers = config_dict.get("providers", {})
    supervisor_provider = config_dict.get("supervisor", {}).get("provider", "openai")
    worker_providers = set()
    for w in config_dict.get("workers", {}).values():
        worker_providers.add(w.get("provider", "openai"))

    all_providers = {supervisor_provider} | worker_providers

    for provider in all_providers:
        if provider == "openai" and not os.environ.get("OPENAI_API_KEY"):
            pconf = providers.get("openai", {})
            if not pconf.get("api_key"):
                issues.append("OpenAI API key not set. Run: set OPENAI_API_KEY=your-key")
        elif provider == "anthropic" and not os.environ.get("ANTHROPIC_API_KEY"):
            pconf = providers.get("anthropic", {})
            if not pconf.get("api_key"):
                issues.append("Anthropic API key not set. Run: set ANTHROPIC_API_KEY=your-key")
        elif provider == "ollama":
            base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434")
            try:
                import httpx
                with httpx.Client(timeout=3.0) as client:
                    client.get(f"{base}/api/tags")
            except ImportError:
                pass
            except Exception:
                issues.append("Ollama not reachable at default URL. Ensure 'ollama serve' is running.")

    return issues
