from __future__ import annotations

import json
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PROVIDER_KINDS = ("ollama", "openai")
REASONING_LEVELS = ("off", "low", "medium", "high")


class ProviderError(Exception):
    """A model provider request failed."""


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    kind: str
    base_url: str
    model: str
    api_key_env: str = ""
    daily_request_limit: int | None = None
    timeout: int = 120
    reasoning_effort: str = ""
    max_tokens: int | None = None


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class ChatResult:
    text: str
    tool_calls: tuple[ToolCall, ...] = field(default_factory=tuple)


def _api_key(provider: ProviderConfig) -> str:
    """Environment variable first, then the encrypted key store under the same name."""
    if not provider.api_key_env:
        return ""
    key = os.environ.get(provider.api_key_env, "")
    if key:
        return key
    from .keystore import KeyStoreError, get_key

    try:
        key = get_key(provider.api_key_env) or ""
    except KeyStoreError as error:
        raise ProviderError(f"environment variable {provider.api_key_env} is not set and the key store "
                            f"could not be read: {error}") from error
    if not key:
        raise ProviderError(f"set environment variable {provider.api_key_env} or run "
                            f"`agentbhai keys set {provider.api_key_env}`")
    return key


def _headers(provider: ProviderConfig) -> dict[str, str]:
    key = _api_key(provider) if provider.kind == "openai" else ""
    return {"Authorization": f"Bearer {key}"} if key else {}


def _to_wire(provider: ProviderConfig, messages: list[dict]) -> list[dict]:
    """Translate neutral tool-call history into each API's shape."""
    wire = []
    for message in messages:
        if message.get("role") == "assistant" and message.get("tool_calls"):
            calls = message["tool_calls"]
            if provider.kind == "ollama":
                wire.append({"role": "assistant", "content": message.get("content") or "",
                             "tool_calls": [{"function": {"name": c["name"], "arguments": c["arguments"]}}
                                            for c in calls]})
            else:
                wire.append({"role": "assistant", "content": message.get("content") or None,
                             "tool_calls": [{"id": c["id"], "type": "function",
                                             "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}}
                                            for c in calls]})
        elif message.get("role") == "tool":
            if provider.kind == "ollama":
                wire.append({"role": "tool", "content": message["content"], "tool_name": message.get("name", "")})
            else:
                wire.append({"role": "tool", "tool_call_id": message["tool_call_id"], "content": message["content"]})
        else:
            wire.append({"role": message["role"], "content": message.get("content", "")})
    return wire


def _request(provider: ProviderConfig, messages: list[dict], stream: bool,
             tools: list[dict] | None = None) -> tuple[str, dict, dict[str, str]]:
    base = provider.base_url.rstrip("/")
    if provider.kind not in PROVIDER_KINDS:
        raise ProviderError(f"unsupported provider kind: {provider.kind}")
    payload: dict = {"model": provider.model, "stream": stream, "messages": _to_wire(provider, messages)}
    if tools:
        payload["tools"] = tools
    effort = provider.reasoning_effort
    if provider.kind == "ollama":
        if effort:
            payload["think"] = effort != "off"
        if provider.max_tokens:
            payload["options"] = {"num_predict": provider.max_tokens}
        return f"{base}/api/chat", payload, {}
    if effort and effort != "off":
        payload["reasoning_effort"] = effort
    if provider.max_tokens:
        payload["max_tokens"] = provider.max_tokens
    return f"{base}/chat/completions", payload, _headers(provider)


@contextmanager
def _open(url: str, payload: dict | None, headers: dict[str, str], timeout: int, method: str = "POST"):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = Request(url, data=data, headers={"Content-Type": "application/json", **headers}, method=method)
    try:
        response = urlopen(request, timeout=timeout)
    except HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace").strip()[:500]
        raise ProviderError(f"HTTP {error.code}: {detail or error.reason}") from error
    except (URLError, TimeoutError, OSError) as error:
        raise ProviderError(f"cannot reach {url}: {getattr(error, 'reason', error)}") from error
    try:
        yield response
    except (TimeoutError, OSError) as error:
        raise ProviderError(f"connection lost: {error}") from error
    finally:
        response.close()


def _read_json(response) -> object:
    try:
        return json.loads(response.read().decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ProviderError(f"unreadable response: {error}") from error


def _parse_arguments(raw: object) -> dict:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        try:
            value = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return {"_unparsed_arguments": raw}
        return value if isinstance(value, dict) else {"_unparsed_arguments": raw}
    return {}


def chat_result(provider: ProviderConfig, messages: list[dict], tools: list[dict] | None = None) -> ChatResult:
    url, payload, headers = _request(provider, messages, stream=False, tools=tools)
    with _open(url, payload, headers, provider.timeout) as response:
        result = _read_json(response)

    try:
        message = result["message"] if provider.kind == "ollama" else result["choices"][0]["message"]
    except (KeyError, IndexError, TypeError):
        message = None
    if not isinstance(message, dict):
        raise ProviderError("provider returned no message")
    content = message.get("content") if isinstance(message.get("content"), str) else ""
    calls = []
    for index, call in enumerate(message.get("tool_calls") or []):
        function = call.get("function", {}) if isinstance(call, dict) else {}
        if isinstance(function, dict) and function.get("name"):
            calls.append(ToolCall(str(call.get("id") or f"call_{index}"), str(function["name"]),
                                  _parse_arguments(function.get("arguments"))))
    if not content.strip() and not calls:
        raise ProviderError("provider returned no answer content")
    return ChatResult(content.strip(), tuple(calls))


def chat(provider: ProviderConfig, messages: list[dict]) -> str:
    return chat_result(provider, messages).text


def stream_chat(provider: ProviderConfig, messages: list[dict]) -> Iterator[str]:
    """Yield non-empty answer chunks: Ollama sends NDJSON, OpenAI-compatible servers send SSE.
    Reasoning ("thinking") text is not yielded."""
    url, payload, headers = _request(provider, messages, stream=True)
    with _open(url, payload, headers, provider.timeout) as response:
        for raw in response:
            line = raw.decode("utf-8", errors="replace").strip()
            if provider.kind == "openai":
                if not line.startswith("data:"):
                    continue
                line = line[5:].strip()
                if line == "[DONE]":
                    return
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as error:
                raise ProviderError(f"unreadable stream event: {line[:200]}") from error
            if not isinstance(event, dict):
                continue
            if event.get("error"):
                raise ProviderError(f"provider stream error: {event['error']}")
            if provider.kind == "ollama":
                message = event.get("message")
                chunk = message.get("content") if isinstance(message, dict) else None
            else:
                try:
                    chunk = event["choices"][0].get("delta", {}).get("content")
                except (KeyError, IndexError, TypeError, AttributeError):
                    chunk = None
            if isinstance(chunk, str) and chunk:
                yield chunk
            if provider.kind == "ollama" and event.get("done"):
                return


def embed(provider: ProviderConfig, texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    base = provider.base_url.rstrip("/")
    if provider.kind == "ollama":
        url, payload, headers = f"{base}/api/embed", {"model": provider.model, "input": texts}, {}
    elif provider.kind == "openai":
        url, payload, headers = f"{base}/embeddings", {"model": provider.model, "input": texts}, _headers(provider)
    else:
        raise ProviderError(f"unsupported provider kind: {provider.kind}")
    with _open(url, payload, headers, provider.timeout) as response:
        result = _read_json(response)
    try:
        if provider.kind == "ollama":
            vectors = result["embeddings"]
        else:
            vectors = [item["embedding"] for item in sorted(result["data"], key=lambda d: d.get("index", 0))]
    except (KeyError, TypeError) as error:
        raise ProviderError("embedding response has no vectors") from error
    if len(vectors) != len(texts) or not all(isinstance(v, list) and v for v in vectors):
        raise ProviderError(f"expected {len(texts)} embeddings, got {len(vectors)}")
    return [[float(x) for x in vector] for vector in vectors]


# Ollama model management

def list_ollama_models(base_url: str, timeout: int = 15) -> list[dict]:
    with _open(f"{base_url.rstrip('/')}/api/tags", None, {}, timeout, method="GET") as response:
        result = _read_json(response)
    models = result.get("models", []) if isinstance(result, dict) else []
    return sorted((m for m in models if isinstance(m, dict) and isinstance(m.get("name"), str)),
                  key=lambda m: m["name"])


def show_ollama_model(base_url: str, name: str, timeout: int = 30) -> dict:
    with _open(f"{base_url.rstrip('/')}/api/show", {"model": name}, {}, timeout) as response:
        result = _read_json(response)
    if not isinstance(result, dict):
        raise ProviderError("unexpected /api/show response")
    return result


def delete_ollama_model(base_url: str, name: str, timeout: int = 30) -> None:
    with _open(f"{base_url.rstrip('/')}/api/delete", {"model": name}, {}, timeout, method="DELETE"):
        pass


def pull_ollama_model(base_url: str, name: str, on_progress: Callable[[str], None],
                      timeout: int = 3600) -> None:
    with _open(f"{base_url.rstrip('/')}/api/pull", {"model": name, "stream": True}, {}, timeout) as response:
        last = ""
        for raw in response:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("error"):
                raise ProviderError(f"pull failed: {event['error']}")
            status = str(event.get("status", ""))
            if event.get("total") and event.get("completed") is not None:
                status += f" {event['completed'] * 100 // max(event['total'], 1)}%"
            if status and status != last:
                on_progress(status)
                last = status
