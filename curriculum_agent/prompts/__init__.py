"""
Prompt versioning — first-class prompt objects with hash-based identity.

Usage
-----
    from curriculum_agent.prompts.concept import CONCEPT_SYSTEM, CONCEPT_USER

    system_text = CONCEPT_SYSTEM.render()
    user_text   = CONCEPT_USER.render(
        name=profile.name,
        background=profile.background,
        ...
    )

Registry
--------
    from curriculum_agent.prompts import registry

    all_prompts   = registry.all()            # dict[full_name, Prompt]
    cache_key_part = registry.registry_hash() # aggregate hash of all registered prompts

Prompt identity
---------------
    full_name = "{name}-v{version}-{hash}"

The hash is SHA-256 of the stripped template content (first 8 hex chars).
Changing the template changes the hash even if name/version are not updated.
Registering an identical prompt twice (same full_name) is a silent no-op.
"""

from __future__ import annotations

import hashlib
import re
from typing import ClassVar

from pydantic import BaseModel, computed_field, model_validator

_VAR_RE = re.compile(r"\{\{(\w+)\}\}")


class PromptRegistry:
    """
    Singleton registry — all Prompt objects self-register on construction.

    The registry hash is the stable aggregate identity of all registered prompts.
    Use it as a component of the eval cache key so that any prompt change
    invalidates previously cached generation outputs.
    """

    _instance: ClassVar[PromptRegistry | None] = None

    def __new__(cls) -> PromptRegistry:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._prompts: dict[str, Prompt] = {}
        return cls._instance

    def register(self, prompt: Prompt) -> None:
        """Register a prompt. Idempotent — re-registering the same full_name is a no-op."""
        if prompt.full_name not in self._prompts:
            self._prompts[prompt.full_name] = prompt

    def all(self) -> dict[str, Prompt]:
        return dict(self._prompts)

    def registry_hash(self) -> str:
        """Stable 16-char hex hash of all registered prompts. Changes when any prompt changes."""
        combined = "|".join(
            f"{name}:{p.hash}"
            for name, p in sorted(self._prompts.items())
        )
        return hashlib.sha256(combined.encode()).hexdigest()[:16]


registry = PromptRegistry()


class Prompt(BaseModel):
    """
    A versioned, named prompt template.

    Variables use {{double_curly_braces}} syntax. Single braces are passed through
    unchanged, so the template can safely contain JSON examples with {}.

    The hash is computed from the template content and is included in full_name,
    providing a tamper-evident identity even when the human version is stale.
    """

    name: str
    version: str
    template: str
    variables: list[str] = []

    model_config = {"frozen": True}

    @computed_field
    @property
    def hash(self) -> str:
        return hashlib.sha256(self.template.strip().encode()).hexdigest()[:8]

    @computed_field
    @property
    def full_name(self) -> str:
        return f"{self.name}-v{self.version}-{self.hash}"

    @model_validator(mode="after")
    def _register(self) -> Prompt:
        registry.register(self)
        return self

    def render(self, **kwargs: object) -> str:
        """
        Render the template by substituting {{variable}} placeholders.

        Raises ValueError if any declared variable is absent from kwargs,
        or if the template contains a {{placeholder}} not provided in kwargs.
        """
        missing = set(self.variables) - set(kwargs)
        if missing:
            raise ValueError(
                f"Prompt '{self.full_name}' missing required variables: {missing}"
            )

        def _replace(m: re.Match) -> str:  # type: ignore[type-arg]
            key = m.group(1)
            if key not in kwargs:
                raise ValueError(
                    f"Prompt '{self.full_name}': template uses {{{{key}}}} "
                    f"but '{key}' was not provided"
                )
            return str(kwargs[key])

        return _VAR_RE.sub(_replace, self.template)
