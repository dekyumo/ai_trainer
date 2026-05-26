"""
Shared Pydantic models for the AI Trainer curriculum harness.
"""

from __future__ import annotations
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
    native_language_code: str = "en"   # ISO 639-1 code, e.g. "th", "ja", "en"
    language_prompt: str
    background: str
    domain: str
    course_topic: str
    search_qualifier: str = ""
    # Short native-language phrase prepended to every concept query to anchor it in the
    # right subject area. e.g. "生成AI" for a Japanese AI learner, "AI ใช้งาน" for Thai.
    # Keeps generic concept names (chunking, hallucination, temperature…) unambiguous.
    domain_qualifier: str = ""
    # Short native-language phrase that replaces the full domain string in Pass-B
    # (authentic domain document) searches. e.g. "人事管理" or "製粉業".
    # Should be 2–4 words; Tavily recommends focused queries under 400 chars.
    vfs_domain_assets: list[str] = Field(default_factory=list)
    domain_agents: list[DomainAgentSpec] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Research / search results
# ---------------------------------------------------------------------------

from typing import Literal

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

class Concept(BaseModel):
    name: str
    name_native: str | None = None            # concept name as a native-language search phrase; None for English learners
    description: str                          # technical definition of the concept
    domain_examples: list[str] = Field(default_factory=list)  # seeds: how the concept appears in the learner's domain work
    domain_exercises: list[str] = Field(default_factory=list) # seeds: hands-on tasks grounded in the domain
    tags: list[str] = Field(default_factory=list)
    references: list[Resource] = Field(default_factory=list)
    prerequisite_concepts: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Curriculum plan
# ---------------------------------------------------------------------------

class AlignmentRow(BaseModel):
    concept: str
    means: list[str]       # ordered teaching activities for this concept
    learner_action: str    # what the learner concretely does at the end
    outcome: str           # measurable learning outcome


class Module(BaseModel):
    id: str
    title: str
    description: str
    concept: str      # single concept this module teaches (one module per concept)
    sequence: int     # ordering within the course (foundational concepts first)


class CurriculumPlan(BaseModel):
    """
    Curriculum header — title and description only.

    Modules and alignment rows are stored as individually addressable documents
    in the WorkspaceStore. To read the full curriculum combine
    get_singleton(CurriculumPlan) with list_all(Module) and list_all(AlignmentRow).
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

class VFSFile(BaseModel):
    path: str
    content: str


class ModuleContent(BaseModel):
    module_id: str
    markdown: str                              # full Markdown with enforced section structure
    resource_urls: list[str] = Field(default_factory=list)
    vfs_files: list[VFSFile] = Field(default_factory=list)  # files generated for this module's exercises


# ---------------------------------------------------------------------------
# Playground manifest (output consumed by the TypeScript playground)
# ---------------------------------------------------------------------------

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


class ResourceRerankResult(BaseModel):
    """LLM reranker output — selected URLs that are genuinely relevant to the module concept."""
    selected_urls: list[str]


# ---------------------------------------------------------------------------
# Playground generation models
# ---------------------------------------------------------------------------

class ToolParam(BaseModel):
    """A single parameter exposed by a domain tool to the LLM."""
    name: str
    description: str


class ToolSpec(BaseModel):
    """
    Spec for one generated domain tool — produced by the clustering LLM call.
    The Python generator templates this into a TypeScript AgentTool file.
    """
    tool_id: str           # e.g. "sensor_lookup"
    agent_id: str          # which DomainAgentSpec owns this tool
    label: str             # UI display label, e.g. "Sensor Data"
    description: str       # seen by the LLM when deciding to call the tool
    params: list[ToolParam]
    assigned_files: list[str]  # VFS paths this tool reads
    purpose: str           # brief justification for this assignment


class PlaygroundClusterResult(BaseModel):
    """
    Output of the tool-file clustering LLM call.
    Maps domain agents to their VFS files and generates their system prompts.
    """
    tool_specs: list[ToolSpec]
    unassigned_files: list[str]        # VFS files not assigned to any tool
    agent_system_prompts: dict[str, str]  # agent_id → full system prompt
