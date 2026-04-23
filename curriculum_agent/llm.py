"""
LLM client — Gemini via langchain_google_genai.

Environment variables (loaded from .env):
    GOOGLE_API_KEY   required
    GEMINI_MODEL     optional, default: gemini-2.0-flash

Every call is appended to logs/llm_calls.txt with ==== separators.
"""

from __future__ import annotations

import base64
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Type, TypeVar, overload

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


def _make_llm(temperature: float, max_tokens: int) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=_model_name(),
        google_api_key=_api_key(),
        temperature=temperature,
        max_output_tokens=max_tokens,
    )


def _to_langchain(messages: list[dict[str, str]]) -> list[BaseMessage]:
    result: list[BaseMessage] = []
    for m in messages:
        role, content = m["role"], m["content"]
        if role == "system":
            result.append(SystemMessage(content=content))
        elif role == "user":
            result.append(HumanMessage(content=content))
        elif role == "assistant":
            result.append(AIMessage(content=content))
    return result


def _inject_image(
    messages: list[dict[str, str]],
    image_bytes: bytes,
    mime_type: str,
) -> list[BaseMessage]:
    """Convert messages and embed image_bytes into the last user message."""
    lc = _to_langchain(messages[:-1])
    last = messages[-1]
    b64 = base64.b64encode(image_bytes).decode()
    lc.append(HumanMessage(content=[
        {"type": "text", "text": last["content"]},
        {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
    ]))
    return lc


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


def _label(schema: Any, tools: Any, image_bytes: Any) -> str:
    parts = ["chat"]
    if image_bytes is not None:
        parts.append("vision")
    if tools:
        parts.append("tools")
    if schema is not None:
        parts.append("schema")
    return "+".join(parts)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# if called with pydantic structured output of type T, returns type T
@overload
async def chat(messages: list[dict[str, str]], *, schema: Type[T], tools: list | None = ...,
    image_bytes: bytes | None = ...,  mime_type: str = ..., temperature: float = ...,
    max_tokens: int = ...) -> T: ...

# else returns a string
@overload
async def chat(
    messages: list[dict[str, str]], *, schema: None = None, tools: list | None = ...,
    image_bytes: bytes | None = ..., mime_type: str = ...,
    temperature: float = ..., max_tokens: int = ...) -> str: ...


async def chat(
    messages: list[dict[str, str]],
    *,
    schema: Type[T] | None = None,
    tools: list | None = None,
    image_bytes: bytes | None = None,
    mime_type: str = "image/jpeg",
    temperature: float = 0.3,
    max_tokens: int = 4096,
) -> str | T:
    """
    Call the LLM

    Parameters
    ----------
    messages    List of dicts with content and roles (system / user / assistant).
    schema      Pydantic model → structured output.  Mutually exclusive with tools.
    tools       Langchain tool list → bind_tools (for tool-calling flows).
    image_bytes Embed image into the last user message (vision).
    mime_type   MIME type of image_bytes (default: image/jpeg).
    temperature Sampling temperature.
    max_tokens  Maximum output tokens.
    """
    label = _label(schema, tools, image_bytes)
    llm = _make_llm(temperature, max_tokens)

    if tools:
        llm = llm.bind_tools(tools)

    lc_messages = (
        _inject_image(messages, image_bytes, mime_type)
        if image_bytes is not None
        else _to_langchain(messages)
    )

    if schema is not None:
        result = await llm.with_structured_output(schema).ainvoke(lc_messages)
        _log(messages, result.model_dump_json(indent=2), label)
        return result  # type: ignore[return-value]

    result = await llm.ainvoke(lc_messages)
    response = str(result.content)
    _log(messages, response, label)
    return response
