"""
LLM client — Gemini via langchain_google_genai.

Environment variables (loaded from .env):
    GOOGLE_API_KEY   required
    GEMINI_MODEL     optional, default: gemini-2.0-flash

Every call is appended to logs/llm_calls.txt with ==== separators.

Log entry ID:  <log_prefix>-<llm_call_number>

log_prefix is built by each layer and passed down:
  orchestrator  →  make_log_prefix(user_input_number)          e.g. "a3f1c2e4-1"
  agent         →  f"{log_prefix}-{agent_name}"                e.g. "a3f1c2e4-1-materials_agent"
  chat()        →  f"{log_prefix}-{call_number}"               e.g. "a3f1c2e4-1-materials_agent-17"

This scheme naturally extends when agents call other agents — each layer just appends its name.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Type, TypeVar, overload

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel

load_dotenv()

T = TypeVar("T", bound=BaseModel)

_LOG_DIR = Path(__file__).parent / "logs"
_DEFAULT_MODEL = "gemini-2.0-flash"

# Process-level identifiers — fixed for the lifetime of this process
_PROCESS_HASH: str = uuid.uuid4().hex[:8]
_llm_call_counter: int = 0



def make_log_prefix(user_input_number: int) -> str:
    return f"{_PROCESS_HASH}-{user_input_number}"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _model_name(cheaper_model: bool = False) -> str:
    model_name_key = "GEMINI_MODEL_LITER" if cheaper_model else "GEMINI_MODEL"
    return os.environ.get(model_name_key, _DEFAULT_MODEL)


def _api_key() -> str:
    key = os.environ.get("GOOGLE_API_KEY", "")
    if not key:
        raise RuntimeError("GOOGLE_API_KEY is not set. Add it to your .env file.")
    return key


def _make_llm(temperature: float, max_tokens: int, cheaper_model: bool = False) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=_model_name(cheaper_model),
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


def _lc_to_dicts(messages: list[BaseMessage]) -> list[dict[str, str]]:
    """Convert langchain messages to plain dicts for logging."""
    result = []
    for m in messages:
        if isinstance(m, SystemMessage):
            result.append({"role": "system", "content": str(m.content)})
        elif isinstance(m, HumanMessage):
            content = m.content if isinstance(m.content, str) else str(m.content)
            result.append({"role": "user", "content": content})
        elif isinstance(m, AIMessage):
            parts = [str(m.content)] if m.content else []
            if getattr(m, "tool_calls", None):
                parts.append(f"[tool_calls: {json.dumps(m.tool_calls, default=str)}]")
            result.append({"role": "assistant", "content": "\n".join(parts)})
        elif isinstance(m, ToolMessage):
            result.append({"role": "tool", "content": str(m.content)[:500]})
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


def _log(
    messages: list[dict],
    response: str,
    label: str,
    log_prefix: str,
    call_number: int,
) -> None:
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    call_id = f"{log_prefix}-{call_number}" if log_prefix else str(call_number)
    lines = [f"==== {ts}  [{call_id}]  [{label}]  model={_model_name()} ===="]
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

@overload
async def chat(messages: list[dict[str, str]], *, schema: Type[T], tools: list | None = ...,
    image_bytes: bytes | None = ..., mime_type: str = ..., temperature: float = ...,
    max_tokens: int = ..., log_prefix: str = ..., cheaper_model: bool = ...) -> T: ...

@overload
async def chat(
    messages: list[dict[str, str]], *, schema: None = None, tools: list | None = ...,
    image_bytes: bytes | None = ..., mime_type: str = ...,
    temperature: float = ..., max_tokens: int = ...,
    log_prefix: str = ..., cheaper_model: bool = ...) -> str: ...


async def chat(
    messages: list[dict[str, str]],
    *,
    schema: Type[T] | None = None,
    tools: list | None = None,
    image_bytes: bytes | None = None,
    mime_type: str = "image/jpeg",
    temperature: float = 0.3,
    max_tokens: int = 4096,
    log_prefix: str = "",
    cheaper_model: bool = False,
) -> str | T:
    """
    Call the LLM.

    Parameters
    ----------
    messages      List of dicts with content and roles (system / user / assistant).
    schema        Pydantic model → structured output.  Mutually exclusive with tools.
    tools         Langchain tool list → bind_tools (for tool-calling flows).
    image_bytes   Embed image into the last user message (vision).
    mime_type     MIME type of image_bytes (default: image/jpeg).
    temperature   Sampling temperature.
    max_tokens    Maximum output tokens.
    log_prefix    Caller-supplied prefix for the log ID, e.g. "a3f1c2e4-1-materials_agent".
                  chat() appends the global call number to form the final ID.
                  Build with make_log_prefix() + agent name; empty string produces bare call number.
    """
    global _llm_call_counter
    _llm_call_counter += 1
    call_number = _llm_call_counter

    label = _label(schema, tools, image_bytes)
    llm = _make_llm(temperature, max_tokens, cheaper_model)

    if tools:
        llm = llm.bind_tools(tools)

    lc_messages = (
        _inject_image(messages, image_bytes, mime_type)
        if image_bytes is not None
        else _to_langchain(messages)
    )

    if schema is not None:
        result = await llm.with_structured_output(schema).ainvoke(lc_messages)
        _log(messages, result.model_dump_json(indent=2), label, log_prefix, call_number)
        return result  # type: ignore[return-value]

    result = await llm.ainvoke(lc_messages)
    result = result.content
    if isinstance(result, list):
        result = result[0]["text"]
    response = str(result)
    _log(messages, response, label, log_prefix, call_number)
    return response


async def chat_agentic(
    messages: list[BaseMessage],
    *,
    tools: list,
    log_prefix: str = "",
    temperature: float = 0.2,
    max_tokens: int = 4096,
) -> AIMessage:
    """
    Multi-turn agentic variant of chat().

    Accepts langchain BaseMessage objects directly so the caller can maintain a
    conversation history that includes AIMessage + ToolMessage objects.
    Returns the raw AIMessage so the caller can inspect tool_calls.

    Used by the orchestrator's tool-calling loop and the data_agent mini-session.

    Parameters
    ----------
    messages      Full conversation history as langchain BaseMessage objects.
    tools         Tools to bind to the LLM for this call.
    log_prefix    Same semantics as in chat() — caller appends its own name before passing.
    temperature   Sampling temperature.
    max_tokens    Maximum output tokens.
    """
    global _llm_call_counter
    _llm_call_counter += 1
    call_number = _llm_call_counter

    llm = _make_llm(temperature, max_tokens).bind_tools(tools)
    result: AIMessage = await llm.ainvoke(messages)

    log_messages = _lc_to_dicts(messages)
    parts = [str(result.content)] if result.content else []
    if getattr(result, "tool_calls", None):
        parts.append(f"[tool_calls: {json.dumps(result.tool_calls, default=str)}]")
    _log(log_messages, "\n".join(parts) or "(empty)", "chat+tools", log_prefix, call_number)

    return result
