"""
Research store — chromadb-backed embeddings database for all search results.

All search agents push raw content here. Curriculum and materials agents
query it semantically, keeping LLM context lean and enabling result reuse
across pipeline retries without re-fetching the internet.

Usage:
    store = ResearchStore()
    store.add(url="...", title="...", content="...", source_type="webpage", concept_tags=["tokenization"])
    results = store.query("how transformers tokenize text", top_k=5)
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import chromadb
from chromadb.utils.embedding_functions import SentenceTransformerEmbeddingFunction

_DB_PATH = Path(__file__).parent / ".research_db"
_COLLECTION_NAME = "research"
# Runs fully locally — no API key required.
# "all-MiniLM-L6-v2" is fast and lightweight; swap to "all-mpnet-base-v2"
# for higher quality at the cost of ~3× more RAM and compute.
_EMBED_MODEL = "all-MiniLM-L6-v2"


class ResearchStore:
    def __init__(self, db_path: Path = _DB_PATH) -> None:
        db_path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(db_path))
        ef = SentenceTransformerEmbeddingFunction(model_name=_EMBED_MODEL)
        self._col = self._client.get_or_create_collection(
            name=_COLLECTION_NAME,
            embedding_function=ef,
            metadata={"hnsw:space": "cosine"},
        )

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def add(
        self,
        *,
        url: str,
        title: str,
        content: str,
        source_type: str,
        concept_tags: list[str] | None = None,
    ) -> str:
        """Add a research document. Returns the document id."""
        doc_id = hashlib.sha256(url.encode()).hexdigest()[:16]
        # Truncate very long content — embeddings max ~8k tokens
        truncated = content[:12_000]
        self._col.upsert(
            ids=[doc_id],
            documents=[truncated],
            metadatas=[
                {
                    "url": url,
                    "title": title,
                    "source_type": source_type,
                    "concept_tags": ",".join(concept_tags or []),
                }
            ],
        )
        return doc_id

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def query(self, text: str, top_k: int = 6) -> list[dict[str, Any]]:
        """Return the top_k most semantically relevant research documents."""
        results = self._col.query(
            query_texts=[text],
            n_results=min(top_k, max(self._col.count(), 1)),
            include=["documents", "metadatas", "distances"],
        )
        out: list[dict[str, Any]] = []
        docs = results.get("documents", [[]])[0]
        metas = results.get("metadatas", [[]])[0]
        dists = results.get("distances", [[]])[0]
        for doc, meta, dist in zip(docs, metas, dists):
            out.append(
                {
                    "content": doc,
                    "url": meta.get("url", ""),
                    "title": meta.get("title", ""),
                    "source_type": meta.get("source_type", ""),
                    "concept_tags": meta.get("concept_tags", "").split(","),
                    "score": round(1 - dist, 4),
                }
            )
        return out

    def count(self) -> int:
        return self._col.count()

    def reset(self) -> None:
        """Drop and recreate the collection (for testing)."""
        self._client.delete_collection(_COLLECTION_NAME)
        self._col = self._client.get_or_create_collection(
            name=_COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
