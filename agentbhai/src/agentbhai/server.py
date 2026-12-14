from __future__ import annotations

import hmac
import ipaddress
import json
import re
import socket
import sys
import time
import uuid
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol
from urllib.parse import parse_qs, quote, unquote, urlsplit

from .agent import GROUNDING_RULES, format_evidence, read_memory
from .dashboard import (MEDIA_TYPES, apply_action, clipit_action, clipit_media, media_path, render_clipit,
                        render_dashboard, render_episode, render_run)
from .lessons import relevant_lessons
from .personas import Persona, load_personas
from .providers import ProviderConfig, ProviderError, embed
from .router import Completion
from .semantic import find_evidence
from .workspace import WorkspaceError

MAX_BODY = 2 * 1024 * 1024
MODEL_PREFIX = "agentbhai"


class StreamingCompleter(Protocol):
    def complete(self, messages: list[dict]) -> Completion: ...
    def stream(self, messages: list[dict]) -> tuple[str, Iterator[str]]: ...


class RequestError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


_ASKS_FOR_JSON = re.compile(r"\b(return|reply|respond|output|answer)\b[^.\n]{0,40}\bJSON\b", re.I)


def wants_json(body: dict) -> bool:
    """JSON mode: response_format asks for it, or the last user turn says e.g. "Return ONLY JSON"."""
    fmt = body.get("response_format")
    if isinstance(fmt, dict) and fmt.get("type") in ("json_object", "json_schema"):
        return True
    messages = body.get("messages")
    last = messages[-1] if isinstance(messages, list) and messages and isinstance(messages[-1], dict) else {}
    return last.get("role") == "user" and bool(_ASKS_FOR_JSON.search(_text(last.get("content"))))


def coerce_json(text: str) -> str:
    """Return the first JSON object in a reply (models sometimes wrap it in fences or prose); else unchanged."""
    stripped = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text.strip())
    decoder = json.JSONDecoder()
    for start in [m.start() for m in re.finditer(r"\{", stripped)][:20]:
        try:
            value, _ = decoder.raw_decode(stripped[start:])
        except ValueError:
            continue
        if isinstance(value, dict):
            return json.dumps(value, ensure_ascii=False)
    return text


def _persona_for(model: str, personas: dict[str, Persona], default: str) -> Persona:
    if model in ("", MODEL_PREFIX, "auto"):
        return personas.get(default, personas["assistant"])
    prefix = MODEL_PREFIX + ":"
    if model.startswith(prefix) and model[len(prefix):] in personas:
        return personas[model[len(prefix):]]
    raise RequestError(404, f"Unknown model '{model}'. GET /v1/models lists the available ones.")


def build_chat_messages(root: Path, body: dict, default_persona: str = "assistant",
                        embedder: ProviderConfig | None = None) -> tuple[str, list[dict]]:
    """Ground the client's conversation: our persona and rules lead, evidence joins the last user turn."""
    raw = body.get("messages")
    if not isinstance(raw, list) or not raw:
        raise RequestError(400, "'messages' must be a non-empty list.")
    model = str(body.get("model") or MODEL_PREFIX)
    persona = _persona_for(model, load_personas(root), default_persona)
    client_system, turns = [], []
    for message in raw:
        if not isinstance(message, dict) or message.get("role") not in ("system", "developer", "user", "assistant"):
            raise RequestError(400, "Each message needs a role of system, developer, user or assistant.")
        text = _text(message.get("content"))
        if message["role"] in ("system", "developer"):
            client_system.append(text)
        else:
            turns.append({"role": message["role"], "content": text})
    if not turns or turns[-1]["role"] != "user":
        raise RequestError(400, "The last message must come from the user.")

    question = turns[-1]["content"]
    hits = find_evidence(root, question, 5, embedder)
    system = f"{persona.instructions}\n\n{GROUNDING_RULES}"
    memory = read_memory(root)
    if memory:
        system += f"\n\nStanding instructions from the workspace owner:\n{memory}"
    lessons = relevant_lessons(root, question)
    if lessons:
        system += "\n\nLessons from earlier runs:\n" + "\n".join(f"- {l}" for l in lessons)
    if any(client_system):
        system += "\n\nClient instructions:\n" + "\n".join(s for s in client_system if s)
    if wants_json(body):
        system += ("\n\nOutput format: the client parses your reply as JSON. Reply with exactly one valid JSON "
                   "object and nothing else: no Markdown fences, no prose, no citation markers.")
    turns[-1] = {"role": "user", "content": f"{question}\n\nWorkspace passages:\n{format_evidence(hits)}"}
    return model, [{"role": "system", "content": system}, *turns]


def anthropic_to_chat(body: dict) -> dict:
    """Map an Anthropic Messages request onto the chat-completions shape build_chat_messages takes."""
    system = body.get("system")
    messages = []
    if system:
        messages.append({"role": "system", "content": _text(system) if isinstance(system, list) else str(system)})
    raw = body.get("messages")
    if not isinstance(raw, list) or not raw:
        raise RequestError(400, "'messages' must be a non-empty list.")
    for message in raw:
        if not isinstance(message, dict) or message.get("role") not in ("user", "assistant"):
            raise RequestError(400, "Anthropic messages need a role of user or assistant.")
        messages.append({"role": message["role"], "content": _text(message.get("content"))})
    return {"model": body.get("model"), "messages": messages}


def make_handler(root: Path, router: StreamingCompleter | None, api_key: str = "",
                 default_persona: str = "assistant",
                 embedder: ProviderConfig | None = None) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "AgentBhai"

        def log_message(self, format: str, *args: object) -> None:
            return None

        def _send(self, status: int, data: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status: int, payload: dict) -> None:
            self._send(status, json.dumps(payload).encode("utf-8"), "application/json")

        def _error(self, status: int, message: str) -> None:
            if urlsplit(self.path).path.rstrip("/").endswith("/messages"):
                kind = {401: "authentication_error", 404: "not_found_error"}.get(
                    status, "invalid_request_error" if status < 500 else "api_error")
                return self._json(status, {"type": "error", "error": {"type": kind, "message": message}})
            self._json(status, {"error": {"message": message, "type": "invalid_request_error"
                                          if status < 500 else "provider_error"}})

        def _authorized(self) -> bool:
            if not api_key:
                return True
            query = parse_qs(urlsplit(self.path).query).get("key", [""])[0]
            candidates = [self.headers.get("Authorization", "").removeprefix("Bearer ").strip(),
                          self.headers.get("x-api-key", "").strip(), query]
            if any(c and hmac.compare_digest(c.encode(), api_key.encode()) for c in candidates):
                return True
            self._error(401, "Missing or invalid API key.")
            return False

        def do_GET(self) -> None:
            if not self._authorized():
                return
            path = unquote(urlsplit(self.path).path).rstrip("/")
            if path in ("", "/dashboard") or path.startswith("/dashboard/"):
                return self._dashboard_get(path)
            if path not in ("/v1/models", "/models"):
                return self._error(404, f"No route for GET {path}")
            ids = [MODEL_PREFIX] + [f"{MODEL_PREFIX}:{slug}" for slug in load_personas(root)]
            self._json(200, {"object": "list", "data": [
                {"id": i, "object": "model", "created": 0, "owned_by": "agentbhai"} for i in ids]})

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0 or length > MAX_BODY:
                raise RequestError(413 if length > MAX_BODY else 400, "Request body is missing or too large.")
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (json.JSONDecodeError, UnicodeDecodeError) as error:
                raise RequestError(400, f"Invalid JSON: {error}") from error
            if not isinstance(body, dict):
                raise RequestError(400, "Request body must be a JSON object.")
            return body

        def _key_qs(self) -> str:
            key = parse_qs(urlsplit(self.path).query).get("key", [""])[0]
            return f"?key={quote(key)}" if key else ""

        def _html(self, status: int, page: str) -> None:
            data = page.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'unsafe-inline'; media-src 'self'; img-src 'self'; "
                             "form-action 'self'; frame-ancestors 'none'")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _dashboard_get(self, path: str) -> None:
            qs = self._key_qs()
            flash = parse_qs(urlsplit(self.path).query).get("msg", [""])[0][:300]
            if path in ("", "/dashboard"):
                return self._html(200, render_dashboard(root, qs))
            if path.startswith("/dashboard/media/"):
                return self._media(media_path(root, path.removeprefix("/dashboard/media/")))
            parts = path.split("/")
            if path == "/dashboard/clipit":
                return self._html(200, render_clipit(root, qs, flash))
            if len(parts) == 5 and parts[2] == "clipit-media":
                return self._media(clipit_media(root, parts[3], parts[4]))
            if len(parts) == 4:
                renderer = {"runs": render_run, "episode": render_episode}.get(parts[2])
                if renderer is not None:
                    page = (renderer(root, parts[3], qs) if renderer is render_run
                            else renderer(root, parts[3], qs, flash))
                    if page is not None:
                        return self._html(200, page)
            self._error(404, f"No dashboard page {path}")

        def _media(self, file: Path | None) -> None:
            if file is None:
                return self._error(404, "No such media file.")
            size = file.stat().st_size
            start, end = 0, size - 1
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", "").strip())
            ranged = bool(match and (match.group(1) or match.group(2)))
            if ranged:
                if match.group(1):
                    start = int(match.group(1))
                    end = min(int(match.group(2)), size - 1) if match.group(2) else size - 1
                else:
                    start = max(size - int(match.group(2)), 0)
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if ranged else 200)
            self.send_header("Content-Type", MEDIA_TYPES[file.suffix.lower()])
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.send_header("X-Content-Type-Options", "nosniff")
            if ranged:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with file.open("rb") as handle:
                handle.seek(start)
                remaining = end - start + 1
                try:
                    while remaining > 0:
                        chunk = handle.read(min(1 << 20, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
                    pass

        def _dashboard_action(self, path: str) -> None:
            parts = path.split("/")
            is_clipit = path == "/dashboard/clipit/action"
            if not is_clipit and (len(parts) != 5 or parts[2] != "episode" or parts[4] != "action"):
                return self._error(404, f"No route for POST {path}")
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > 8192:
                return self._error(413, "Form too large.")
            form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode("utf-8", "replace")).items()}
            try:
                message = clipit_action(root, form) if is_clipit else apply_action(root, parts[2], parts[3], form)
            except WorkspaceError as error:
                message = f"Not done: {error}"
            qs = self._key_qs()
            page = "/dashboard/clipit" if is_clipit else f"/dashboard/{parts[2]}/{quote(parts[3])}"
            location = f"{page}{qs}{'&' if qs else '?'}msg={quote(message)}"
            self.send_response(303)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_POST(self) -> None:
            if not self._authorized():
                return
            path = urlsplit(self.path).path.rstrip("/")
            if path.startswith("/dashboard/"):
                return self._dashboard_action(unquote(path))
            routes = {"/v1/chat/completions": self._chat, "/chat/completions": self._chat,
                      "/v1/messages": self._messages, "/v1/embeddings": self._embeddings,
                      "/embeddings": self._embeddings}
            if path not in routes:
                return self._error(404, f"No route for POST {path}")
            try:
                body = self._body()
                if path.endswith("embeddings"):
                    return routes[path](body)
                if router is None:
                    raise RequestError(503, "No model is configured for this server.")
                routes[path](body)
            except RequestError as error:
                self._error(error.status, str(error))
            except ProviderError as error:
                self._error(502, str(error))

        def _chat(self, body: dict) -> None:
            model, messages = build_chat_messages(root, body, default_persona, embedder)
            if body.get("stream"):
                return self._stream_openai(model, messages)
            completion = router.complete(messages)
            text = coerce_json(completion.text) if wants_json(body) else completion.text
            self._json(200, {
                "id": f"chatcmpl-{uuid.uuid4().hex}", "object": "chat.completion", "created": int(time.time()),
                "model": model, "system_fingerprint": completion.provider,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text},
                             "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            })

        def _messages(self, body: dict) -> None:
            model, messages = build_chat_messages(root, anthropic_to_chat(body), default_persona, embedder)
            if body.get("stream"):
                return self._stream_anthropic(model, messages)
            completion = router.complete(messages)
            self._json(200, {
                "id": f"msg_{uuid.uuid4().hex}", "type": "message", "role": "assistant", "model": model,
                "content": [{"type": "text", "text": completion.text}],
                "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": 0, "output_tokens": 0},
            })

        def _embeddings(self, body: dict) -> None:
            if embedder is None:
                raise RequestError(501, "No embedding model is configured (set \"embedding\" in agentbhai.json "
                                        "or start the server with --embed-model).")
            raw = body.get("input")
            texts = [raw] if isinstance(raw, str) else raw
            if not isinstance(texts, list) or not texts or not all(isinstance(t, str) and t for t in texts):
                raise RequestError(400, "'input' must be a non-empty string or list of non-empty strings.")
            if len(texts) > 256:
                raise RequestError(400, "At most 256 inputs per request.")
            vectors = embed(embedder, texts)
            self._json(200, {"object": "list", "model": embedder.model,
                             "data": [{"object": "embedding", "index": i, "embedding": v}
                                      for i, v in enumerate(vectors)],
                             "usage": {"prompt_tokens": 0, "total_tokens": 0}})

        def _start_sse(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

        def _stream_openai(self, model: str, messages: list[dict]) -> None:
            provider, chunks = router.stream(messages)  # ProviderError here becomes a normal 502
            chunk_id, created = f"chatcmpl-{uuid.uuid4().hex}", int(time.time())

            def event(delta: dict, finish: str | None = None) -> bytes:
                payload = {"id": chunk_id, "object": "chat.completion.chunk", "created": created, "model": model,
                           "system_fingerprint": provider,
                           "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
                return f"data: {json.dumps(payload)}\n\n".encode("utf-8")

            self._start_sse()
            try:
                self.wfile.write(event({"role": "assistant"}))
                for chunk in chunks:
                    self.wfile.write(event({"content": chunk}))
                    self.wfile.flush()
                self.wfile.write(event({}, "stop"))
            except ProviderError as error:
                self.wfile.write(f"data: {json.dumps({'error': {'message': str(error)}})}\n\n".encode())
            except (BrokenPipeError, ConnectionResetError):
                return
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()

        def _stream_anthropic(self, model: str, messages: list[dict]) -> None:
            _, chunks = router.stream(messages)

            def event(name: str, data: dict) -> bytes:
                return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode("utf-8")

            self._start_sse()
            try:
                self.wfile.write(event("message_start", {"type": "message_start", "message": {
                    "id": f"msg_{uuid.uuid4().hex}", "type": "message", "role": "assistant", "model": model,
                    "content": [], "stop_reason": None, "stop_sequence": None,
                    "usage": {"input_tokens": 0, "output_tokens": 0}}}))
                self.wfile.write(event("content_block_start", {"type": "content_block_start", "index": 0,
                                                               "content_block": {"type": "text", "text": ""}}))
                for chunk in chunks:
                    self.wfile.write(event("content_block_delta", {"type": "content_block_delta", "index": 0,
                                                                   "delta": {"type": "text_delta", "text": chunk}}))
                    self.wfile.flush()
                self.wfile.write(event("content_block_stop", {"type": "content_block_stop", "index": 0}))
                self.wfile.write(event("message_delta", {"type": "message_delta",
                                                         "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                                                         "usage": {"output_tokens": 0}}))
                self.wfile.write(event("message_stop", {"type": "message_stop"}))
            except ProviderError as error:
                self.wfile.write(event("error", {"type": "error",
                                                 "error": {"type": "api_error", "message": str(error)}}))
            except (BrokenPipeError, ConnectionResetError):
                return
            self.wfile.flush()

    return Handler


def make_server(root: Path, router: StreamingCompleter | None, host: str = "127.0.0.1", port: int = 8765,
                api_key: str = "", default_persona: str = "assistant",
                embedder: ProviderConfig | None = None) -> ThreadingHTTPServer:
    try:
        loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = False
    if not loopback and not api_key:
        raise WorkspaceError("Refusing to listen on a non-loopback address without an API key; "
                             "set AGENTBHAI_SERVER_KEY.")
    return _ExclusiveServer((host, port), make_handler(root, router, api_key, default_persona, embedder))


class _ExclusiveServer(ThreadingHTTPServer):
    # SO_REUSEADDR on Windows lets a second server bind a port that is already in use, so requests silently go
    # to whichever process the OS picks. Refuse a taken port instead.
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self) -> None:
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()
