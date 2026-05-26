"""
Disk cache for eval generation outputs.

Cache key: (registry_hash, input_hash) → JSON file.

The registry_hash changes whenever any registered prompt changes, which
invalidates all cached generation outputs — correct coarse-grained invalidation.
The input_hash is SHA-256 of the JSON-serialised case input.

Cache files live in evals/cache/ (gitignored).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

_CACHE_DIR = Path(__file__).parent / "cache"

class EvalCache:
    def __init__(self, cache_dir: Path = _CACHE_DIR) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def input_hash(input_data: dict[str, Any]) -> str:
        serialised = json.dumps(input_data, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(serialised.encode()).hexdigest()[:16]

    def _path(self, registry_hash: str, input_hash: str) -> Path:
        return self.cache_dir / f"{registry_hash}_{input_hash}.json"

    def get(self, registry_hash: str, input_hash: str) -> dict[str, Any] | None:
        path = self._path(registry_hash, input_hash)
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return None

    def set(self, registry_hash: str, input_hash: str, output: dict[str, Any]) -> None:
        path = self._path(registry_hash, input_hash)
        path.write_text(
            json.dumps(output, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def hit_rate(self, registry_hash: str, input_hashes: list[str]) -> tuple[int, int]:
        """Return (hits, total) for a given registry_hash and set of input hashes."""
        hits = sum(
            1 for h in input_hashes
            if self._path(registry_hash, h).exists()
        )
        return hits, len(input_hashes)
