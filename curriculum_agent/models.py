"""
Shared Pydantic models for the AI Trainer curriculum harness.
"""

from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Learner profile
# ---------------------------------------------------------------------------

class AgentParam(BaseModel):
    name: str
    description: str


class DomainAgentSpec(BaseModel):
    id: str
    description: str
    tools: list[str] = Field(default_factory=list)
    params: list[AgentParam] = Field(default_factory=list)


class LearnerProfile(BaseModel):
    name: str
    language_prompt: str
    background: str
    domain: str
    course_topic: str
    vfs_domain_assets: list[str] = Field(default_factory=list)
    domain_agents: list[DomainAgentSpec] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Research / search results
# ---------------------------------------------------------------------------

ResourceType = Literal["webpage", "youtube", "image", "book"]


class Resource(BaseModel):
    type: ResourceType
    url: str
    title: str
    description: str
    concept_tags: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Concepts
# ---------------------------------------------------------------------------

BloomLevel = Literal["remember", "understand", "apply", "analyse", "evaluate", "create"]


class Concept(BaseModel):
    name: str
    description: str                          # technical definition of the concept
    domain_examples: list[str] = Field(default_factory=list) # concrete illustrations in the learner's own domain
    domain_exercises: list[str] = Field(default_factory=list) # hands-on tasks grounded in the domain
    tags: list[str] = Field(default_factory=list)
    references: list[Resource] = Field(default_factory=list)
    prerequisite_concepts: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Curriculum plan
# ---------------------------------------------------------------------------

class AlignmentRow(BaseModel):
    concept: str
    means: list[str]    # ordered sequence of learning activities for this concept (e.g. video → reading → playground exercise)
    learner_action: str
    outcome: str


MaterialSpecType = Literal["pdf", "fake_doc", "tool_spec", "agent_spec"]


class MaterialSpec(BaseModel):
    type: MaterialSpecType
    id: str
    description: str
    related_concepts: list[str] = Field(default_factory=list)


class Module(BaseModel):
    id: str
    title: str
    description: str
    concepts: list[str]       # concept names
    sequence: int
    bloom_level: BloomLevel   # culminating cognitive demand for this module
    # Modules must form an ascending arc across the course:
    # early modules → remember/understand; mid → apply/analyse; late → evaluate/create


class CurriculumPlan(BaseModel):
    """
    Curriculum header — title and description only.

    Modules, alignment rows, and materials are stored as individually
    addressable documents in the WorkspaceStore. To read the full curriculum
    use list_modules(), list_alignment_rows(), and list_materials() from
    workspace_tools, or access them directly via WorkspaceStore.
    """
    title: str
    description: str


# ---------------------------------------------------------------------------
# Judge verdict
# ---------------------------------------------------------------------------

class FrameworkResult(BaseModel):
    framework: str
    passed: bool
    score: float          # 0–1
    critique: str


class JudgeVerdict(BaseModel):
    passed: bool
    score: float          # 0–1 aggregate
    framework_results: dict[str, FrameworkResult]
    overall_critique: str
    suggestions: list[str]


# ---------------------------------------------------------------------------
# Module content
# ---------------------------------------------------------------------------

class ModuleContent(BaseModel):
    module_id: str
    markdown: str         # full Markdown source
    resource_urls: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Playground manifest (output consumed by the TypeScript playground)
# ---------------------------------------------------------------------------

class VFSFile(BaseModel):
    path: str
    content: str


class PlaygroundManifest(BaseModel):
    domain: str
    course_topic: str
    vfs_files: list[VFSFile] = Field(default_factory=list)
    domain_agents: list[DomainAgentSpec] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Structured-output response wrappers (used with chat(schema=...))
# ---------------------------------------------------------------------------

class ConceptListResponse(BaseModel):
    concepts: list[Concept]


class VFSFilesResponse(BaseModel):
    files: list[VFSFile]


# ---------------------------------------------------------------------------
# Retrieval agent models
# ---------------------------------------------------------------------------

class ResourceAnalysis(BaseModel):
    """LLM analysis of a page or video — gate + progressive disclosure."""
    passed: bool
    gate_reason: str        # one sentence: why accepted or rejected
    one_liner: str          # one sentence describing the resource
    summary_200: str        # ~200 word summary for the materials agent


RetrievedResourceType = Literal["page", "image", "video"]


class RetrievedResource(BaseModel):
    url: str
    type: RetrievedResourceType
    title: str
    one_liner: str
    summary_200: str
    full_text: str              # full page text / transcript / image caption
    passed: bool = True
    gate_reason: str = ""
    # concept_tags removed — semantic search handles concept matching
