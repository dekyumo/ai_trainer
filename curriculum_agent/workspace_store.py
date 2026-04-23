"""
WorkspaceStore — per-learner JSON-backed store for all curriculum artefacts.

Directory layout:
    curriculum_agent/workspaces/<learner>/
        learnerprofile.json
        curriculumplan.json
        playgroundmanifest.json
        concepts/           one JSON file per Concept
        modules/            one JSON file per Module
        alignment_rows/     one JSON file per AlignmentRow
        materials/          one JSON file per MaterialSpec
        module_contents/    one JSON file per ModuleContent

Two document kinds:

  List types  (Concept, Module, AlignmentRow, MaterialSpec, ModuleContent)
      Each document has a natural ID derived from its fields (see _LIST_TYPES).
      Full CRUD: save, get, list_all, update, delete, replace_all.

  Singleton types  (LearnerProfile, CurriculumPlan, PlaygroundManifest)
      Exactly one document per type per learner.
      API: upsert_singleton, get_singleton.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Type, TypeVar

from pydantic import BaseModel

from curriculum_agent.models import (
    AlignmentRow,
    Concept,
    CurriculumPlan,
    LearnerProfile,
    MaterialSpec,
    Module,
    ModuleContent,
    PlaygroundManifest,
)

T = TypeVar("T", bound=BaseModel)

_BASE_DIR = Path(__file__).parent / "workspaces"


def _slugify(s: str) -> str:
    return re.sub(r"[^\w]", "_", s).lower().strip("_")


# ---------------------------------------------------------------------------
# Type registries
# (subdir_name, id_extractor)
# ---------------------------------------------------------------------------

_LIST_TYPES: dict[type, tuple[str, Callable[[Any], str]]] = {
    Concept:       ("concepts",        lambda c: _slugify(c.name)),
    Module:        ("modules",         lambda m: m.id),
    AlignmentRow:  ("alignment_rows",  lambda r: _slugify(r.concept)),
    MaterialSpec:  ("materials",       lambda m: m.id),
    ModuleContent: ("module_contents", lambda mc: mc.module_id),
}

_SINGLETON_TYPES: set[type] = {LearnerProfile, CurriculumPlan, PlaygroundManifest}


# ---------------------------------------------------------------------------
# WorkspaceStore
# ---------------------------------------------------------------------------

class WorkspaceStore:
    """
    JSON document store scoped to a single learner.

    All reads/writes are plain JSON files; Pydantic handles (de)serialisation.
    No network calls, no embeddings — use ResourceStore for semantic search.
    """

    def __init__(self, learner_name: str, base_dir: Path = _BASE_DIR) -> None:
        self._root = base_dir / _slugify(learner_name)
        self._root.mkdir(parents=True, exist_ok=True)

    # ── Internal ─────────────────────────────────────────────────────────────

    def _dir_for(self, type_: type) -> Path:
        if type_ not in _LIST_TYPES:
            raise KeyError(f"{type_.__name__} is not a registered list type")
        subdir, _ = _LIST_TYPES[type_]
        d = self._root / subdir
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _extract_id(self, obj: BaseModel) -> str:
        type_ = type(obj)
        if type_ not in _LIST_TYPES:
            raise KeyError(f"{type_.__name__} is not a registered list type")
        _, id_fn = _LIST_TYPES[type_]
        return id_fn(obj)

    # ── List-type CRUD ────────────────────────────────────────────────────────

    def save(self, obj: T) -> str:
        """Persist a list-type document. Returns its assigned ID."""
        id_ = self._extract_id(obj)
        (self._dir_for(type(obj)) / f"{id_}.json").write_text(
            obj.model_dump_json(indent=2), encoding="utf-8"
        )
        return id_

    def get(self, type_: Type[T], id_: str) -> T | None:
        """Retrieve a document by ID. Returns None if not found."""
        path = self._dir_for(type_) / f"{id_}.json"
        if not path.exists():
            return None
        return type_.model_validate_json(path.read_text(encoding="utf-8"))

    def list_all(self, type_: Type[T]) -> list[tuple[str, T]]:
        """Return all documents as (id, object) pairs, sorted by ID."""
        results: list[tuple[str, T]] = []
        for f in sorted(self._dir_for(type_).glob("*.json")):
            try:
                results.append((f.stem, type_.model_validate_json(f.read_text(encoding="utf-8"))))
            except Exception:
                pass
        return results

    def update(self, type_: Type[T], id_: str, patch: dict[str, Any]) -> T | None:
        """
        Partially update a document — only fields present in patch are changed.
        Unknown keys in patch are silently ignored.
        Returns the updated document, or None if the ID does not exist.
        """
        obj = self.get(type_, id_)
        if obj is None:
            return None
        valid_patch = {k: v for k, v in patch.items() if k in obj.model_fields}
        updated = obj.model_copy(update=valid_patch)
        self.save(updated)
        return updated

    def delete(self, type_: Type[T], id_: str) -> bool:
        """Delete a document by ID. Returns True if it existed."""
        path = self._dir_for(type_) / f"{id_}.json"
        if path.exists():
            path.unlink()
            return True
        return False

    def replace_all(self, objects: list[T]) -> list[str]:
        """
        Atomically replace the entire collection for a type.
        Deletes all existing documents, then saves the new list.
        Returns the list of new IDs.
        """
        if not objects:
            return []
        type_ = type(objects[0])
        for f in self._dir_for(type_).glob("*.json"):
            f.unlink()
        return [self.save(obj) for obj in objects]

    # ── Singleton CRUD ────────────────────────────────────────────────────────

    def upsert_singleton(self, obj: T) -> None:
        """Persist a singleton document (LearnerProfile, CurriculumPlan, PlaygroundManifest)."""
        if type(obj) not in _SINGLETON_TYPES:
            raise KeyError(f"{type(obj).__name__} is not a registered singleton type")
        path = self._root / f"{type(obj).__name__.lower()}.json"
        path.write_text(obj.model_dump_json(indent=2), encoding="utf-8")

    def get_singleton(self, type_: Type[T]) -> T | None:
        """Retrieve a singleton document. Returns None if not yet persisted."""
        if type_ not in _SINGLETON_TYPES:
            raise KeyError(f"{type_.__name__} is not a registered singleton type")
        path = self._root / f"{type_.__name__.lower()}.json"
        if not path.exists():
            return None
        return type_.model_validate_json(path.read_text(encoding="utf-8"))

    # ── Utility ───────────────────────────────────────────────────────────────

    def status(self) -> dict[str, Any]:
        """Return a count summary of all document types in the workspace."""
        return {
            "root": str(self._root),
            "learner_profile": self.get_singleton(LearnerProfile) is not None,
            "curriculum_plan": self.get_singleton(CurriculumPlan) is not None,
            "playground_manifest": self.get_singleton(PlaygroundManifest) is not None,
            "concepts": len(self.list_all(Concept)),
            "modules": len(self.list_all(Module)),
            "alignment_rows": len(self.list_all(AlignmentRow)),
            "materials": len(self.list_all(MaterialSpec)),
            "module_contents": len(self.list_all(ModuleContent)),
        }
