from __future__ import annotations

import dataclasses
import itertools
import json
import os
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .providers import REASONING_LEVELS, ProviderConfig, ProviderError, ToolCall, chat, chat_result, stream_chat

CONFIG_FILE = "agentbhai.json"


def _read_config(root: Path) -> dict | None:
    path = root / CONFIG_FILE
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ProviderError(f"Invalid {CONFIG_FILE}: {error}") from error
    if not isinstance(raw, dict):
        raise ProviderError(f"{CONFIG_FILE} must contain a JSON object.")
    return raw


def load_settings(root: Path) -> dict:
    """Agent settings from agentbhai.json; absent file means defaults."""
    raw = _read_config(root) or {}
    allowed = raw.get("allowed_commands", [])
    if not isinstance(allowed, list) or not all(isinstance(c, str) and c.strip() for c in allowed):
        raise ProviderError('"allowed_commands" must be a list of non-empty strings.')
    for key in ("auto_approve_writes", "native_tools"):
        if not isinstance(raw.get(key, False), bool):
            raise ProviderError(f'"{key}" must be true or false.')
    return {"allowed_commands": [c.strip() for c in allowed],
            "auto_approve_writes": raw.get("auto_approve_writes", False),
            "native_tools": raw.get("native_tools", False)}


@dataclass(frozen=True)
class Completion:
    text: str
    provider: str
    tool_calls: tuple[ToolCall, ...] = field(default_factory=tuple)


def _provider_from_entry(entry: object, label: str) -> ProviderConfig:
    if not isinstance(entry, dict):
        raise ProviderError(f"{label} must be an object.")
    missing = [key for key in ("name", "kind", "base_url", "model") if not str(entry.get(key, "")).strip()]
    if missing:
        raise ProviderError(f"{label} is missing: {', '.join(missing)}")
    name = entry["name"]
    if entry["kind"] not in ("ollama", "openai"):
        raise ProviderError(f'Provider "{name}" kind must be "ollama" or "openai".')
    if "api_key" in entry:
        raise ProviderError(f'Provider "{name}": do not store keys in {CONFIG_FILE}; use "api_key_env" '
                            "with an environment variable or `agentbhai keys set`.")
    for key in ("daily_request_limit", "max_tokens"):
        value = entry.get(key)
        if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
            raise ProviderError(f'Provider "{name}" {key} must be a positive integer.')
    effort = entry.get("reasoning_effort", "")
    if effort and effort not in REASONING_LEVELS:
        raise ProviderError(f'Provider "{name}" reasoning_effort must be one of {", ".join(REASONING_LEVELS)}.')
    return ProviderConfig(
        name=str(name), kind=entry["kind"], base_url=str(entry["base_url"]), model=str(entry["model"]),
        api_key_env=str(entry.get("api_key_env", "")), daily_request_limit=entry.get("daily_request_limit"),
        timeout=int(entry.get("timeout", 120)), reasoning_effort=effort, max_tokens=entry.get("max_tokens"),
    )


def load_providers(
    root: Path, model: str = "", ollama_url: str = "http://localhost:11434"
) -> list[ProviderConfig]:
    """An explicit --model selects a single local Ollama provider; otherwise read the workspace config."""
    if model.strip():
        return [ProviderConfig("ollama", "ollama", ollama_url, model.strip())]
    raw = _read_config(root)
    if raw is None:
        raise ProviderError(
            f"No model configured. Pass --model, set AGENTBHAI_MODEL, or create {root / CONFIG_FILE} "
            "(see agentbhai.example.json)."
        )
    entries = raw.get("providers")
    if not isinstance(entries, list) or not entries:
        raise ProviderError(f'{CONFIG_FILE} must contain a non-empty "providers" list.')
    return [_provider_from_entry(entry, f"Provider #{index}") for index, entry in enumerate(entries, start=1)]


def load_embedder(root: Path, embed_model: str = "",
                  ollama_url: str = "http://localhost:11434") -> ProviderConfig | None:
    """--embed-model picks a local Ollama embedding model; otherwise the config's "embedding" entry, if any."""
    if embed_model.strip():
        return ProviderConfig("embedding", "ollama", ollama_url, embed_model.strip())
    raw = _read_config(root) or {}
    entry = raw.get("embedding")
    if entry is None:
        return None
    if isinstance(entry, dict) and "name" not in entry:
        entry = {**entry, "name": "embedding"}
    return _provider_from_entry(entry, '"embedding"')


def with_reasoning(providers: list[ProviderConfig], level: str) -> list[ProviderConfig]:
    if not level:
        return providers
    if level not in REASONING_LEVELS:
        raise ProviderError(f"Reasoning must be one of {', '.join(REASONING_LEVELS)}.")
    return [dataclasses.replace(p, reasoning_effort=level) for p in providers]


class Router:
    """Tries providers in priority order, skipping any over quota or cooling down, and failing over on errors."""

    COOLDOWN_SECONDS = 60.0
    _TRANSIENT = ("HTTP 429", "HTTP 500", "HTTP 502", "HTTP 503", "HTTP 504", "cannot reach", "connection lost")

    def __init__(self, providers: list[ProviderConfig], usage_path: Path) -> None:
        if not providers:
            raise ProviderError("No providers configured.")
        self.providers = providers
        self.usage_path = usage_path
        self._lock = threading.Lock()
        self._cooling: dict[str, float] = {}
        self._stored_keys: set[str] | None = None

    def _note_failure(self, provider: str, error: ProviderError) -> None:
        """Rate limits, overloads and timeouts bench a provider briefly so later calls don't wait on it."""
        if any(marker in str(error) for marker in self._TRANSIENT):
            self._cooling[provider] = time.monotonic() + self.COOLDOWN_SECONDS

    def _load_usage(self) -> dict:
        try:
            data = json.loads(self.usage_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def _record(self, provider: str, success: bool) -> None:
        with self._lock:
            usage = self._load_usage()
            day = usage.setdefault(provider, {}).setdefault(
                date.today().isoformat(), {"requests": 0, "failures": 0}
            )
            day["requests"] += 1
            if not success:
                day["failures"] += 1
            self.usage_path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.usage_path.with_suffix(f".{threading.get_ident()}.tmp")
            temp.write_text(json.dumps(usage, indent=2), encoding="utf-8")
            os.replace(temp, self.usage_path)

    def requests_today(self, provider: str) -> int:
        return self._load_usage().get(provider, {}).get(date.today().isoformat(), {}).get("requests", 0)

    def available(self) -> list[ProviderConfig]:
        within_quota = [
            p for p in self.providers
            if (p.daily_request_limit is None or self.requests_today(p.name) < p.daily_request_limit)
            and self._has_key(p)
        ]
        now = time.monotonic()
        ready = [p for p in within_quota if self._cooling.get(p.name, 0.0) <= now]
        return ready or within_quota  # if everything is cooling down, try anyway

    def _has_key(self, provider: ProviderConfig) -> bool:
        """Providers whose key isn't set yet are skipped, so a config can list future providers."""
        if not provider.api_key_env or os.environ.get(provider.api_key_env):
            return True
        if self._stored_keys is None:
            from .keystore import KeyStoreError, list_keys

            try:
                self._stored_keys = set(list_keys())
            except KeyStoreError:
                self._stored_keys = set()
        return provider.api_key_env in self._stored_keys

    def complete(self, messages: list[dict], tools: list[dict] | None = None) -> Completion:
        errors = []
        candidates = self.available()
        if not candidates:
            raise ProviderError("No provider is available: each has reached its daily limit or has no API key "
                                "set (environment variable or `agentbhai keys set`).")
        for provider in candidates:
            try:
                result = chat_result(provider, messages, tools)
            except ProviderError as error:
                self._record(provider.name, success=False)
                self._note_failure(provider.name, error)
                errors.append(f"{provider.name}: {error}")
                continue
            self._record(provider.name, success=True)
            return Completion(result.text, provider.name, result.tool_calls)
        raise ProviderError("All providers failed:\n  " + "\n  ".join(errors))

    def stream(self, messages: list[dict]) -> tuple[str, Iterator[str]]:
        """Fail over only until the first chunk arrives; later errors reach the caller."""
        errors = []
        candidates = self.available()
        if not candidates:
            raise ProviderError("No provider is available: each has reached its daily limit or has no API key "
                                "set (environment variable or `agentbhai keys set`).")
        for provider in candidates:
            chunks = stream_chat(provider, messages)
            try:
                first = next(chunks)
            except StopIteration:
                self._record(provider.name, success=False)
                errors.append(f"{provider.name}: empty response")
                continue
            except ProviderError as error:
                self._record(provider.name, success=False)
                self._note_failure(provider.name, error)
                errors.append(f"{provider.name}: {error}")
                continue
            self._record(provider.name, success=True)
            return provider.name, itertools.chain([first], chunks)
        raise ProviderError("All providers failed:\n  " + "\n  ".join(errors))

    def fuse(self, messages: list[dict]) -> Completion:
        """Collect a draft from each available provider, then have the first healthy one synthesize them."""
        drafts: list[Completion] = []
        for provider in self.available():
            try:
                drafts.append(Completion(chat(provider, messages), provider.name))
                self._record(provider.name, success=True)
            except ProviderError:
                self._record(provider.name, success=False)
        if not drafts:
            return self.complete(messages)
        if len(drafts) == 1:
            return drafts[0]
        panel = "\n\n".join(f"### Draft from {d.provider}\n{d.text}" for d in drafts)
        judge_messages = messages[:-1] + [
            {
                "role": "user",
                "content": (
                    f"{messages[-1]['content']}\n\nSeveral independent drafts answered this. "
                    "Write one best answer: keep claims the drafts agree on or that the evidence "
                    "supports, drop unsupported ones, and keep valid citations.\n\n" + panel
                ),
            }
        ]
        judged = self.complete(judge_messages)
        return Completion(judged.text, f"fusion({', '.join(d.provider for d in drafts)})->{judged.provider}")
