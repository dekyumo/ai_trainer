"""
LLM client — Gemini via langchain_google_genai.

Environment variables (loaded from .env):
    GOOGLE_API_KEY   required
    GEMINI_MODEL     optional, default: gemini-2.0-flash

Every call is appended to logs/llm_calls.txt with ==== separators.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Type, TypeVar

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

load_dotenv()

T = TypeVar("T", bound=BaseModel)

_LOG_DIR = Path(__file__).parent / "logs"
_DEFAULT_MODEL = "gemini-2.0-flash"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _model_name() -> str:
    return os.environ.get("GEMINI_MODEL", _DEFAULT_MODEL)


def _api_key() -> str:
    key = os.environ.get("GOOGLE_API_KEY", "")
    if not key:
        raise RuntimeError("GOOGLE_API_KEY is not set. Add it to your .env file.")
    return key


def _make_llm(
    temperature: float,
    max_tokens: int,
    json_mode: bool = False,
) -> ChatGoogleGenerativeAI:
    kwargs: dict[str, Any] = {}
    if json_mode:
        kwargs["response_mime_type"] = "application/json"
    return ChatGoogleGenerativeAI(
        model=_model_name(),
        google_api_key=_api_key(),
        temperature=temperature,
        max_output_tokens=max_tokens,
        **kwargs,
    )


def _to_langchain(messages: list[dict[str, str]]) -> list[BaseMessage]:
    result: list[BaseMessage] = []
    for m in messages:
        role = m["role"]
        content = m["content"]
        if role == "system":
            result.append(SystemMessage(content=content))
        elif role == "user":
            result.append(HumanMessage(content=content))
        elif role == "assistant":
            result.append(AIMessage(content=content))
    return result


def _log(messages: list[dict], response: str, label: str) -> None:
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [f"==== {ts}  [{label}]  model={_model_name()} ===="]
    for m in messages:
        lines.append(f"--- {m['role'].upper()} ---")
        lines.append(m["content"])
    lines.append("--- RESPONSE ---")
    lines.append(response)
    lines.append("")
    with (_LOG_DIR / "llm_calls.txt").open("a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def _strip_fences(text: str) -> str:
    """Remove markdown code fences that Gemini sometimes wraps around JSON."""
    text = text.strip()
    m = re.match(r"^```(?:json)?\s*([\s\S]*?)```$", text, re.DOTALL)
    return m.group(1).strip() if m else text


# ---------------------------------------------------------------------------
# Public API (mirrors the previous openai-based interface)
# ---------------------------------------------------------------------------

async def chat(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.3,
    max_tokens: int = 4096,
) -> str:
    """Plain text completion."""
    llm = _make_llm(temperature, max_tokens)
    result = await llm.ainvoke(_to_langchain(messages))
    response = str(result.content)
    _log(messages, response, "chat")
    return response


async def chat_json(
    messages: list[dict[str, str]],
    *,
    temperature: float = 0.2,
    max_tokens: int = 8192,
) -> Any:
    """Completion that returns parsed JSON."""
    llm = _make_llm(temperature, max_tokens, json_mode=True)
    result = await llm.ainvoke(_to_langchain(messages))
    response = _strip_fences(str(result.content))
    _log(messages, response, "chat_json")
    return json.loads(response)


async def chat_structured(
    messages: list[dict[str, str]],
    schema: Type[T],
    *,
    temperature: float = 0.2,
    max_tokens: int = 8192,
) -> T:
    """Completion parsed and validated into a Pydantic model."""
    llm = _make_llm(temperature, max_tokens)
    structured = llm.with_structured_output(schema)
    result = await structured.ainvoke(_to_langchain(messages))
    _log(messages, result.model_dump_json(indent=2), "chat_structured")
    return result  # type: ignore[return-value]
