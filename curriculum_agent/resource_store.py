"""
ResourceStore — per-learner chromadb store for RetrievedResource objects.

Replaces research_store.py. The chromadb collection name is the slugified
learner name, so each learner has a fully isolated resource collection.

Provides full CRUD plus semantic search (the primary access pattern for agents).
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

from curriculum_agent.models import RetrievedResource

_DB_PATH = Path(__file__).parent / ".resource_db"
_EMBED_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"


def _slugify(s: str) -> str:
    return re.sub(r"[^\w]", "_", s).lower().strip("_")


def resource_id(url: str) -> str:
    """Stable ID for a resource — first 16 hex chars of the URL's SHA-256."""
    return hashlib.sha256(url.encode()).hexdigest()[:16]


def _to_meta(r: RetrievedResource) -> dict[str, Any]:
    return {
        "url": r.url,
        "type": r.type,
        "title": r.title,
        "one_liner": r.one_liner,
        "summary_200": r.summary_200,
        "passed": r.passed,
        "gate_reason": r.gate_reason,
    }


def _from_row(id_: str, meta: dict[str, Any], full_text: str) -> RetrievedResource:
    return RetrievedResource(
        url=meta["url"],
        type=meta["type"],  # type: ignore[arg-type]
        title=meta["title"],
        one_liner=meta.get("one_liner", ""),
        summary_200=meta.get("summary_200", ""),
        full_text=full_text,
        passed=bool(meta.get("passed", True)),
        gate_reason=meta.get("gate_reason", ""),
    )


class ResourceStore:
    """
    Chromadb-backed store for RetrievedResource objects, scoped per learner.

    The document embedded in chromadb is full_text (page content / transcript /
    image description), which drives semantic search quality.
    All other fields are stored as metadata and returned verbatim on retrieval.
    """

    def __init__(self, learner_name: str, db_path: Path = _DB_PATH) -> None:
        db_path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(db_path))
        ef = SentenceTransformerEmbeddingFunction(model_name=_EMBED_MODEL)
        self._col = self._client.get_or_create_collection(
            name=_slugify(learner_name),
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )

    # ── CRUD ─────────────────────────────────────────────────────────────────

    def save(self, resource: RetrievedResource) -> str:
        """
        Persist a resource (upsert by URL hash).
        Returns the resource ID. Overwrites any existing entry for the same URL.
        """
        id_ = resource_id(resource.url)
        self._col.upsert(
            ids=[id_],
            documents=[resource.full_text or resource.summary_200 or resource.one_liner],
            metadatas=[_to_meta(resource)],
        )
        return id_

    def get(self, id_: str) -> RetrievedResource | None:
        """Retrieve a resource by its ID. Returns None if not found."""
        result = self._col.get(ids=[id_], include=["documents", "metadatas"])
        if not result["ids"]:
            return None
        return _from_row(id_, result["metadatas"][0], result["documents"][0])

    def get_by_url(self, url: str) -> RetrievedResource | None:
        """Retrieve a resource by its original URL."""
        return self.get(resource_id(url))

    def list_all(
        self, type_filter: str | None = None
    ) -> list[tuple[str, RetrievedResource]]:
        """
        Return all resources as (id, resource) pairs.
        Pass type_filter='page', 'image', or 'video' to restrict results.
        """
        kwargs: dict[str, Any] = {"include": ["documents", "metadatas"]}
        if type_filter:
            kwargs["where"] = {"type": type_filter}
        result = self._col.get(**kwargs)
        return [
            (id_, _from_row(id_, meta, doc))
            for id_, meta, doc in zip(
                result["ids"], result["metadatas"], result["documents"]
            )
        ]

    def delete(self, id_: str) -> bool:
        """Delete a resource by ID. Returns True if it existed."""
        existing = self._col.get(ids=[id_])
        if not existing["ids"]:
            return False
        self._col.delete(ids=[id_])
        return True

    # ── Semantic search ───────────────────────────────────────────────────────

    def search(
        self,
        query: str,
        top_k: int = 6,
        type_filter: str | None = None,
    ) -> list[tuple[str, RetrievedResource]]:
        """
        Semantic search over resource content. Returns (id, resource) pairs
        ranked by relevance (most relevant first).
        Pass type_filter='page', 'image', or 'video' to restrict results.
        """
        n = self._col.count()
        if n == 0:
            return []
        kwargs: dict[str, Any] = {
            "query_texts": [query],
            "n_results": min(top_k, n),
            "include": ["documents", "metadatas", "distances"],
        }
        if type_filter:
            kwargs["where"] = {"type": type_filter}
        results = self._col.query(**kwargs)
        return [
            (id_, _from_row(id_, meta, doc))
            for id_, meta, doc in zip(
                results["ids"][0],
                results["metadatas"][0],
                results["documents"][0],
            )
        ]

    # ── Utility ───────────────────────────────────────────────────────────────

    def count(self, type_filter: str | None = None) -> int:
        """Count stored resources, optionally filtered by type."""
        if type_filter:
            return len(self._col.get(where={"type": type_filter})["ids"])
        return self._col.count()

    def reset(self) -> None:
        """Drop and recreate the collection (destructive — use for fresh starts)."""
        name = self._col.name
        ef = SentenceTransformerEmbeddingFunction(model_name=_EMBED_MODEL)
        self._client.delete_collection(name)
        self._col = self._client.get_or_create_collection(
            name=name,
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )
