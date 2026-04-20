"""
Shared Pydantic models for the AI Trainer curriculum harness.
"""

from __future__ import annotations
from typing import Literal, Optional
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
    description: str
    tags: list[str] = Field(default_factory=list)
    references: list[Resource] = Field(default_factory=list)
    prerequisite_concepts: list[str] = Field(default_factory=list)
    bloom_level: BloomLevel = "understand"


# ---------------------------------------------------------------------------
# Curriculum plan
# ---------------------------------------------------------------------------

class AlignmentRow(BaseModel):
    concept: str
    means: list[str]    # ordered sequence of learning activities for this concept (e.g. video → reading → playground exercise)
    learner_action: str
    outcome: str
    process: str        # learner-centric free-text: how the learner experiences and integrates this concept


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
    concepts: list[str]   # concept names
    sequence: int


class CurriculumPlan(BaseModel):
    title: str
    description: str
    modules: list[Module]
    alignment_table: list[AlignmentRow]
    required_materials: list[MaterialSpec]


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
# Structured-output response wrappers (used with chat_structured)
# ---------------------------------------------------------------------------

class ConceptListResponse(BaseModel):
    concepts: list[Concept]


class VFSFilesResponse(BaseModel):
    files: list[VFSFile]
