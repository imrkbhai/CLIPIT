from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

from .providers import ProviderConfig, ProviderError, embed
from .workspace import TEXT_SUFFIXES, SearchHit, WorkspaceError, search

INDEX_FILE = Path(".agentbhai") / "embeddings.json"
_CHUNK_CHARS = 800
_BATCH = 32
_RRF_K = 60


@dataclass(frozen=True)
class IndexStats:
    files: int
    chunks: int
    embedded: int
    removed: int


def chunk_text(text: str) -> list[tuple[int, str]]:
    """Split on blank lines into chunks of about _CHUNK_CHARS, keeping each chunk's first line number."""
    chunks: list[tuple[int, str]] = []
    start, buffer = 0, []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            if buffer and sum(len(b) for b in buffer) >= _CHUNK_CHARS // 2:
                chunks.append((start, "\n".join(buffer)))
                buffer = []
            continue
        if not buffer:
            start = number
        buffer.append(line.rstrip())
        if sum(len(b) for b in buffer) >= _CHUNK_CHARS:
            chunks.append((start, "\n".join(buffer)))
            buffer = []
    if buffer:
        chunks.append((start, "\n".join(buffer)))
    return chunks


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [round(x / norm, 6) for x in vector]


def _load(root: Path) -> dict:
    path = root / INDEX_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("files"), dict) else {}


def build_index(root: Path, embedder: ProviderConfig) -> IndexStats:
    """Embed sources/ and notes/; unchanged files reuse their stored vectors."""
    index = _load(root)
    if index.get("model") != f"{embedder.kind}:{embedder.model}":
        index = {}
    old_files = index.get("files", {})
    files: dict[str, dict] = {}
    pending: list[tuple[str, int, str]] = []
    for folder in ("sources", "notes"):
        for path in sorted((root / folder).rglob("*")):
            if not path.is_file() or path.suffix.casefold() not in TEXT_SUFFIXES:
                continue
            relative = path.relative_to(root).as_posix()
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError as error:
                raise WorkspaceError(f"Not valid UTF-8 text: {relative}") from error
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if old_files.get(relative, {}).get("sha256") == digest:
                files[relative] = old_files[relative]
                continue
            files[relative] = {"sha256": digest, "chunks": []}
            pending.extend((relative, line, chunk) for line, chunk in chunk_text(text))

    for start in range(0, len(pending), _BATCH):
        batch = pending[start:start + _BATCH]
        vectors = embed(embedder, [chunk for _, _, chunk in batch])
        for (relative, line, chunk), vector in zip(batch, vectors):
            files[relative]["chunks"].append({"line": line, "text": chunk, "vector": _normalize(vector)})

    path = root / INDEX_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"model": f"{embedder.kind}:{embedder.model}", "files": files}), encoding="utf-8")
    temp.replace(path)
    return IndexStats(len(files), sum(len(f["chunks"]) for f in files.values()), len(pending),
                      len(set(old_files) - set(files)))


def semantic_search(root: Path, embedder: ProviderConfig, query: str, limit: int = 5) -> list[SearchHit]:
    index = _load(root)
    if not index or index.get("model") != f"{embedder.kind}:{embedder.model}":
        return []
    query_vector = _normalize(embed(embedder, [query])[0])
    scored = []
    for relative, entry in index["files"].items():
        for chunk in entry.get("chunks", []):
            vector = chunk["vector"]
            if len(vector) == len(query_vector):
                scored.append((sum(a * b for a, b in zip(query_vector, vector)), relative, chunk))
    scored.sort(key=lambda item: -item[0])
    return [SearchHit(relative, chunk["line"], " ".join(chunk["text"].split())[:600], round(score * 1000))
            for score, relative, chunk in scored[:limit]]


def find_evidence(root: Path, query: str, limit: int = 5,
                  embedder: ProviderConfig | None = None) -> list[SearchHit]:
    """Keyword hits, merged with semantic hits by reciprocal rank fusion when an index exists."""
    try:
        keyword = search(root, query, max(limit, 1) * 2)
    except WorkspaceError:
        keyword = []
    semantic: list[SearchHit] = []
    if embedder is not None and (root / INDEX_FILE).is_file():
        try:
            semantic = semantic_search(root, embedder, query, max(limit, 1) * 2)
        except ProviderError:
            semantic = []
    if not semantic:
        return keyword[:limit]
    scores: dict[tuple[str, int], float] = {}
    hits: dict[tuple[str, int], SearchHit] = {}
    for ranked in (semantic, keyword):
        for rank, hit in enumerate(ranked):
            key = (hit.path, hit.line)
            scores[key] = scores.get(key, 0.0) + 1.0 / (_RRF_K + rank + 1)
            hits.setdefault(key, hit)
    ordered = sorted(scores, key=lambda key: -scores[key])
    return [hits[key] for key in ordered[:limit]]
