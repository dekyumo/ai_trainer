"""
Workspace tool surface — plain Python functions callable by the orchestrator LLM.

Each function is a thin, fully-typed wrapper around WorkspaceStore or ResourceStore
with a docstring written for LLM consumption: what it does, when to use it, what
it returns, and any caveats.

Initialisation:
    from curriculum_agent.workspace_tools import init_tools
    init_tools(learner_name)   # call once at orchestrator startup

The orchestrator wraps these functions with @tool (or equivalent) at runtime.
"""

from __future__ import annotations

from typing import Any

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
from curriculum_agent.resource_store import ResourceStore
from curriculum_agent.workspace_store import WorkspaceStore

_ws: WorkspaceStore | None = None
_rs: ResourceStore | None = None


def init_tools(learner_name: str) -> None:
    """Initialise the workspace for a given learner. Must be called before any tool."""
    global _ws, _rs
    _ws = WorkspaceStore(learner_name)
    _rs = ResourceStore(learner_name)


def _w() -> WorkspaceStore:
    if _ws is None:
        raise RuntimeError("Workspace not initialised — call init_tools(learner_name) first.")
    return _ws


def _r() -> ResourceStore:
    if _rs is None:
        raise RuntimeError("Workspace not initialised — call init_tools(learner_name) first.")
    return _rs


# ── Status ────────────────────────────────────────────────────────────────────

def get_workspace_status() -> dict[str, Any]:
    """
    Return a complete summary of the current workspace state.

    Shows counts for every document type and flags which pipeline stages have
    been completed. Always call this first to orient yourself before taking any
    action on the workspace. A missing count (0 or False) indicates that stage
    has not yet run or its output has not been saved.
    """
    status = _w().status()
    status["resources_total"] = _r().count()
    status["resources_pages"] = _r().count("page")
    status["resources_images"] = _r().count("image")
    status["resources_videos"] = _r().count("video")
    return status


# ── LearnerProfile (singleton) ────────────────────────────────────────────────

def get_learner_profile() -> dict | None:
    """
    Retrieve the current learner profile.

    Contains: name, background, domain, course_topic, language_prompt,
    vfs_domain_assets (playground file types), domain_agents (playground agent specs).
    Returns None if the profile has not yet been saved to the workspace.
    Always read the learner profile before generating any curriculum artefacts.
    """
    obj = _w().get_singleton(LearnerProfile)
    return obj.model_dump() if obj else None


# ── CurriculumPlan (singleton) ────────────────────────────────────────────────

def get_curriculum_plan() -> dict | None:
    """
    Retrieve the curriculum plan header (title and description).

    The 'full curriculum' is this header PLUS all modules, alignment rows, and
    materials — call list_modules(), list_alignment_rows(), list_materials() for
    the complete picture. Returns None if no plan has been created yet.
    """
    obj = _w().get_singleton(CurriculumPlan)
    return obj.model_dump() if obj else None


def upsert_curriculum_plan(title: str, description: str) -> dict:
    """
    Create or update the curriculum plan header.

    Only sets the title and high-level description. Modules, alignment rows,
    and materials are managed as separate documents — use their own upsert
    functions to add or modify them. Returns the saved plan.
    """
    plan = CurriculumPlan(title=title, description=description)
    _w().upsert_singleton(plan)
    return plan.model_dump()


# ── Concepts ──────────────────────────────────────────────────────────────────

def list_concepts() -> list[dict]:
    """
    List all learning concepts in the workspace (compact view).

    Returns: id, name, tags for each concept.
    Use get_concept(id) for full detail including description, domain examples,
    domain exercises, and prerequisites.
    Concepts are the atomic knowledge units from which modules are built.
    IDs are slugified concept names (e.g. 'neural_networks', 'gradient_descent').
    """
    return [
        {"id": id_, "name": c.name, "tags": c.tags}
        for id_, c in _w().list_all(Concept)
    ]


def get_concept(concept_id: str) -> dict | None:
    """
    Retrieve a single concept by its workspace ID (slugified name).

    Returns all fields: name, description, domain_examples, domain_exercises,
    tags, prerequisite_concepts, references. Returns None if not found.
    Example ID: 'supervised_learning', 'transformer_architecture'.
    """
    obj = _w().get(Concept, concept_id)
    return obj.model_dump() if obj else None


def upsert_concept(
    name: str,
    description: str,
    tags: list[str],
    prerequisite_concepts: list[str],
    domain_examples: list[str] | None = None,
    domain_exercises: list[str] | None = None,
) -> dict:
    """
    Create or update a concept. The workspace ID is derived from the name.

    domain_examples: concrete illustrations of the concept in the learner's domain.
    domain_exercises: specific hands-on tasks grounded in the domain.
    prerequisite_concepts: list of other concept names this concept builds upon.
    Returns {'id': ..., ...all fields...}.
    """
    obj = Concept(
        name=name,
        description=description,
        tags=tags,
        prerequisite_concepts=prerequisite_concepts,
        domain_examples=domain_examples or [],
        domain_exercises=domain_exercises or [],
    )
    id_ = _w().save(obj)
    return {"id": id_, **obj.model_dump()}


def patch_concept(concept_id: str, changes: dict[str, Any]) -> dict | None:
    """
    Partially update a concept — only fields present in changes are modified.

    Patchable fields: description, domain_examples, domain_exercises, tags,
    prerequisite_concepts.
    Returns the updated concept, or None if concept_id does not exist.
    Example: patch_concept('rag', {'domain_examples': ['checking leave balance before answering HR query']})
    """
    updated = _w().update(Concept, concept_id, changes)
    return updated.model_dump() if updated else None


def delete_concept(concept_id: str) -> bool:
    """
    Delete a concept by ID. Returns True if it existed.

    Also remove the associated alignment row if one exists
    (call delete_alignment_row(concept_id) separately).
    """
    return _w().delete(Concept, concept_id)


# ── Modules ───────────────────────────────────────────────────────────────────

def list_modules() -> list[dict]:
    """
    List all curriculum modules in sequence order (compact view).

    Returns: id, title, sequence, bloom_level, concepts (list of concept names).
    Use get_module(id) for the full module definition including description.
    Module IDs follow the pattern 'module_01', 'module_02', etc.
    This does NOT include written Markdown — use list_module_contents() for that.
    """
    items = sorted(_w().list_all(Module), key=lambda x: x[1].sequence)
    return [
        {"id": id_, "title": m.title, "sequence": m.sequence,
         "bloom_level": m.bloom_level, "concepts": m.concepts}
        for id_, m in items
    ]


def get_module(module_id: str) -> dict | None:
    """
    Retrieve a module definition by ID (e.g. 'module_01').

    Returns: id, title, description, concepts (list of concept names), sequence,
    bloom_level (the module's target cognitive level).
    Does NOT include written Markdown — use get_module_content(module_id) for that.
    Returns None if not found.
    """
    obj = _w().get(Module, module_id)
    return obj.model_dump() if obj else None


def upsert_module(
    id: str,
    title: str,
    description: str,
    concepts: list[str],
    sequence: int,
    bloom_level: str,
) -> dict:
    """
    Create or update a module definition.

    id should follow the pattern 'module_01', 'module_02', etc.
    concepts is a list of concept names that this module teaches (must match
    existing concept names). sequence determines the module's position in the
    course (1-based integer).
    bloom_level is the module's culminating cognitive demand — must be one of:
    remember, understand, apply, analyse, evaluate, create.
    Modules must form an ascending Bloom arc across the course sequence.
    Returns the saved module.
    """
    obj = Module(
        id=id, title=title, description=description,
        concepts=concepts, sequence=sequence,
        bloom_level=bloom_level,  # type: ignore[arg-type]
    )
    _w().save(obj)
    return obj.model_dump()


def patch_module(module_id: str, changes: dict[str, Any]) -> dict | None:
    """
    Partially update a module definition.

    Patchable fields: title, description, concepts, sequence, bloom_level.
    Returns the updated module, or None if not found.
    Example: patch_module('module_02', {'bloom_level': 'apply'})
    """
    updated = _w().update(Module, module_id, changes)
    return updated.model_dump() if updated else None


def delete_module(module_id: str) -> bool:
    """
    Delete a module definition by ID. Returns True if it existed.

    Consider also deleting the associated module content:
    delete_module_content(module_id).
    """
    return _w().delete(Module, module_id)


# ── Alignment rows ────────────────────────────────────────────────────────────

def list_alignment_rows() -> list[dict]:
    """
    List all constructive alignment rows (full view — rows are small).

    Each row maps one concept to: means (ordered list of teaching activities),
    learner_action, and outcome (Bloom-aligned).
    IDs are slugified concept names, matching the concept IDs.
    """
    return [row.model_dump() for _, row in _w().list_all(AlignmentRow)]


def get_alignment_row(concept_id: str) -> dict | None:
    """
    Retrieve the alignment row for a concept by concept ID.

    Returns: concept, means, learner_action, outcome.
    Returns None if no alignment row exists for this concept.
    """
    obj = _w().get(AlignmentRow, concept_id)
    return obj.model_dump() if obj else None


def upsert_alignment_row(
    concept: str,
    means: list[str],
    learner_action: str,
    outcome: str,
) -> dict:
    """
    Create or update the alignment row for a concept.

    concept: concept name (must match an existing concept's name exactly).
    means: ordered list of teaching activities moving up Bloom's hierarchy
           (e.g. ['introductory video', 'concept reading', 'playground exercise']).
    learner_action: what the learner concretely does at the end of these activities.
    outcome: measurable learning outcome (action verb + object, Bloom-aligned).
    Returns the saved row.
    """
    obj = AlignmentRow(
        concept=concept, means=means, learner_action=learner_action,
        outcome=outcome,
    )
    _w().save(obj)
    return obj.model_dump()


def patch_alignment_row(concept_id: str, changes: dict[str, Any]) -> dict | None:
    """
    Partially update an alignment row.

    Patchable fields: means, learner_action, outcome.
    Returns the updated row, or None if not found.
    """
    updated = _w().update(AlignmentRow, concept_id, changes)
    return updated.model_dump() if updated else None


def delete_alignment_row(concept_id: str) -> bool:
    """Delete the alignment row for a concept. Returns True if it existed."""
    return _w().delete(AlignmentRow, concept_id)


# ── Materials ──────────────────────────────────────────────────────────────────

def list_materials() -> list[dict]:
    """
    List all required material specifications (full view — specs are small).

    Each spec has: type (pdf|fake_doc|tool_spec|agent_spec), id, description,
    related_concepts. These are the artefacts the materials agent must produce.
    """
    return [mat.model_dump() for _, mat in _w().list_all(MaterialSpec)]


def get_material(material_id: str) -> dict | None:
    """
    Retrieve a material spec by ID.

    Returns: type, id, description, related_concepts.
    Returns None if not found.
    """
    obj = _w().get(MaterialSpec, material_id)
    return obj.model_dump() if obj else None


def upsert_material(
    id: str,
    type: str,
    description: str,
    related_concepts: list[str],
) -> dict:
    """
    Create or update a material specification.

    type must be one of: pdf, fake_doc, tool_spec, agent_spec.
    related_concepts: list of concept names this material supports.
    Returns the saved spec.
    """
    obj = MaterialSpec(
        id=id, type=type, description=description,  # type: ignore[arg-type]
        related_concepts=related_concepts,
    )
    _w().save(obj)
    return obj.model_dump()


def delete_material(material_id: str) -> bool:
    """Delete a material specification by ID. Returns True if it existed."""
    return _w().delete(MaterialSpec, material_id)


# ── Module contents ────────────────────────────────────────────────────────────

def list_module_contents() -> list[dict]:
    """
    List all written module content (compact view — no Markdown text).

    Returns: module_id, character count, resource URL count for each written module.
    Use get_module_content(module_id) to read the actual Markdown.
    A module_id present in list_modules() but absent here has not yet been written.
    """
    return [
        {"module_id": id_, "chars": len(mc.markdown), "resources": len(mc.resource_urls)}
        for id_, mc in _w().list_all(ModuleContent)
    ]


def get_module_content(module_id: str) -> dict | None:
    """
    Retrieve the written Markdown content for a module.

    Returns: module_id, markdown (full Markdown source), resource_urls.
    Returns None if this module has not yet been written.
    The Markdown is the source for PDF rendering.
    """
    obj = _w().get(ModuleContent, module_id)
    return obj.model_dump() if obj else None


def update_module_content(module_id: str, markdown: str) -> dict:
    """
    Replace the Markdown content of a module.

    Use for targeted edits without re-running the full materials agent.
    Preserves the existing resource_urls list.
    Returns the updated ModuleContent.
    """
    existing = _w().get(ModuleContent, module_id)
    obj = ModuleContent(
        module_id=module_id,
        markdown=markdown,
        resource_urls=existing.resource_urls if existing else [],
    )
    _w().save(obj)
    return obj.model_dump()


def delete_module_content(module_id: str) -> bool:
    """
    Delete the written content for a module. Returns True if it existed.

    The module definition (get_module) is not affected — only the Markdown.
    """
    return _w().delete(ModuleContent, module_id)


# ── Resources (chromadb) ───────────────────────────────────────────────────────

def list_resources(type_filter: str | None = None) -> list[dict]:
    """
    List all retrieved and gated research resources (compact view).

    Returns: id, type, title, one_liner, url for each resource.
    type_filter: restrict to 'page', 'image', or 'video' (None = all types).
    Use get_resource(id) for full detail (summary_200, full_text).
    Use search_resources(query) to find resources by topic.
    """
    return [
        {"id": id_, "type": r.type, "title": r.title, "one_liner": r.one_liner, "url": r.url}
        for id_, r in _r().list_all(type_filter)
    ]


def get_resource(resource_id: str) -> dict | None:
    """
    Retrieve a research resource by its ID (a 16-char hex URL hash).

    Returns all fields: type, title, one_liner, summary_200, full_text, url,
    passed, gate_reason.
    Use list_resources() to browse available IDs, or search_resources() to find
    relevant resources by topic. Returns None if not found.
    """
    obj = _r().get(resource_id)
    return obj.model_dump() if obj else None


def search_resources(
    query: str, top_k: int = 6, type_filter: str | None = None
) -> list[dict]:
    """
    Semantic search over all retrieved research resources.

    Returns the top_k most relevant resources for the query, ranked by similarity
    to the query text. Each result includes: id, type, title, one_liner,
    summary_200, url — enough to decide whether to use a resource in a module.
    type_filter: restrict to 'page', 'image', or 'video' (None = all types).
    Use this before writing or rewriting a module to find the best sources.
    """
    return [
        {
            "id": id_,
            "type": r.type,
            "title": r.title,
            "one_liner": r.one_liner,
            "summary_200": r.summary_200,
            "url": r.url,
        }
        for id_, r in _r().search(query, top_k, type_filter)
    ]


def delete_resource(resource_id: str) -> bool:
    """
    Delete a research resource by ID. Returns True if it existed.

    Use this to prune low-quality or irrelevant resources from the pool so they
    no longer appear in semantic search results or module writing contexts.
    """
    return _r().delete(resource_id)
