/**
 * Hono application — shared between local server and Firebase Cloud Function.
 *
 * Exports:
 *   app           — the Hono instance with all /api/* routes mounted
 *   agentRegistry — domain agent map (used by server.ts for startup logging)
 *   MODEL_ID      — active Gemini model string
 */

import { Hono } from "hono";
import { stream as honoStream } from "hono/streaming";
import { Agent } from "@mariozechner/pi-agent-core";
import { vfsTools } from "./tools/vfs.js";
import { memoryStore, memoryTools, saveMemory } from "./tools/memory.js";
import { domainAgentDefs } from "./agents/registry.js";
import { createOverlordAgent, OVERLORD_SYSTEM_PROMPT } from "./agents/overlord_agent.js";
import { createReviewAgent, REVIEW_SYSTEM_PROMPT } from "./agents/review_agent.js";
import { createJustChatAgent, JUST_CHAT_SYSTEM_PROMPT } from "./agents/just_chat_agent.js";
import { createDomainAgent, getAllToolNames } from "./agents/domain_agents/index.js";
import type { DomainAgentDef } from "./agents/overlord_agent.js";

export const MODEL_ID = process.env.GEMINI_MODEL ?? "gemini-2.5-flash-lite";
const FALLBACK_API_KEY = process.env.GOOGLE_API_KEY ?? "";

if (!FALLBACK_API_KEY) {
  console.warn(
    "Warning: GOOGLE_API_KEY is not set. " +
    "Learners must supply their own API key via the UI (BYOK mode)."
  );
}

// ---------------------------------------------------------------------------
// Agent registries
// ---------------------------------------------------------------------------

export const agentRegistry = new Map<string, DomainAgentDef>(
  domainAgentDefs.map((d) => [d.id, d])
);

const customAgents = new Map<string, DomainAgentDef>();

const systemAgentDefs = new Map<string, DomainAgentDef>([
  ["just_chat", {
    id: "just_chat",
    description: "Open chat — no special role, all tools available",
    systemPrompt: JUST_CHAT_SYSTEM_PROMPT,
    tools: getAllToolNames(),
    params: [],
  }],
  ["overlord", {
    id: "overlord",
    description: "Orchestrator — delegates to specialised sub-agents",
    systemPrompt: OVERLORD_SYSTEM_PROMPT,
    tools: ["save_memory", "recall_memory", "list_memories"],
    params: [],
  }],
  ["review", {
    id: "review",
    description: "Plan/Build/Review — methodical problem solver",
    systemPrompt: REVIEW_SYSTEM_PROMPT,
    tools: ["list_files", "read_file", "save_memory", "recall_memory", "list_memories"],
    params: [],
  }],
]);

// ---------------------------------------------------------------------------
// Session management — keeps Agent instances alive across HTTP requests
// ---------------------------------------------------------------------------

const SESSION_TTL_MS = 30 * 60 * 1000; // 30 minutes

const ALLOWED_MODELS = new Set([
  "gemini-2.5-flash-lite",
  "gemini-2.5-flash",
  "gemini-2.5-pro",
]);

interface Session {
  agent: Agent;
  agentId: string;
  lastUsed: number;
  temperature: number;
  model: string;
}

const sessions = new Map<string, Session>();

function cleanSessions() {
  const now = Date.now();
  for (const [sid, s] of sessions) {
    if (now - s.lastUsed > SESSION_TTL_MS) sessions.delete(sid);
  }
}

// ---------------------------------------------------------------------------
// Run a domain agent to completion and return its final text response
// ---------------------------------------------------------------------------

function makeRunDomainAgent(apiKey: string) {
  return async (
    agentId: string,
    contextVars: Record<string, string>,
    task: string
  ): Promise<string> => {
    const def = agentRegistry.get(agentId);
    if (!def) return `Unknown agent: ${agentId}`;

    const agent = createDomainAgent(def, contextVars, apiKey, MODEL_ID);
    let finalText = "";

    agent.subscribe(async (event) => {
      if (event.type === "agent_end") {
        const last = event.messages[event.messages.length - 1];
        if (last && "role" in last && (last as any).role === "assistant") {
          const content = (last as any).content ?? [];
          finalText = content
            .filter((c: any) => c.type === "text")
            .map((c: any) => (c as any).text as string)
            .join("");
        }
      }
    });

    await agent.prompt(task);
    await agent.waitForIdle();
    return finalText || "(no response)";
  };
}

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------

export const app = new Hono();

// ---------------------------------------------------------------------------
// POST /api/chat  — SSE stream from an agent
// ---------------------------------------------------------------------------

app.post("/api/chat", async (c) => {
  const body = await c.req.json<{
    agent_id: string;
    message: string;
    session_id?: string;
    temperature?: number;
    model?: string;
  }>();

  const { agent_id, message, session_id, temperature = 1.0 } = body;
  const model = body.model && ALLOWED_MODELS.has(body.model) ? body.model : MODEL_ID;

  const apiKey = c.req.header("x-api-key") || FALLBACK_API_KEY;
  if (!apiKey) {
    return c.json({ error: "No API key. Set GOOGLE_API_KEY or provide x-api-key header." }, 401);
  }

  cleanSessions();

  let agent: Agent;
  const existing = session_id ? sessions.get(session_id) : null;

  if (existing && existing.agentId === agent_id && existing.temperature === temperature && existing.model === model) {
    agent = existing.agent;
    existing.lastUsed = Date.now();
  } else {
    const runDomainAgent = makeRunDomainAgent(apiKey);

    if (customAgents.has(agent_id)) {
      agent = createDomainAgent(customAgents.get(agent_id)!, {}, apiKey, model, temperature);
    } else if (agent_id === "overlord") {
      agent = createOverlordAgent(Array.from(agentRegistry.values()), runDomainAgent, apiKey, model, temperature);
    } else if (agent_id === "review") {
      agent = createReviewAgent(apiKey, model, temperature);
    } else if (agent_id === "just_chat") {
      agent = createJustChatAgent(apiKey, model, temperature);
    } else {
      const def = agentRegistry.get(agent_id);
      if (!def) return c.json({ error: `Unknown agent: ${agent_id}` }, 404);
      agent = createDomainAgent(def, {}, apiKey, model, temperature);
    }

    if (session_id) {
      sessions.set(session_id, { agent, agentId: agent_id, lastUsed: Date.now(), temperature, model });
    }
  }

  c.header("Content-Type", "text/event-stream");
  c.header("Cache-Control", "no-cache");
  c.header("Connection", "keep-alive");

  return honoStream(c, async (stream) => {
    const send = (data: object) =>
      stream.write(`data: ${JSON.stringify(data)}\n\n`);

    const unsubscribe = agent.subscribe(async (event) => {
      if (event.type === "message_update") {
        const msg = event.message as any;
        const textParts = (msg.content ?? []).filter((p: any) => p.type === "text");
        if (textParts.length > 0) {
          send({ type: "delta", text: textParts[textParts.length - 1].text });
        }
      }
      if (event.type === "tool_execution_start") {
        send({ type: "tool_start", name: event.toolName, args: event.args });
      }
      if (event.type === "tool_execution_end") {
        send({ type: "tool_end", name: event.toolName, result: event.result });
      }
      if (event.type === "agent_end") {
        send({ type: "done" });
      }
    });

    try {
      await agent.prompt(message);
      await agent.waitForIdle();
    } catch (err: any) {
      send({ type: "error", message: err?.message ?? "Unknown error" });
    } finally {
      unsubscribe();
    }
  });
});

// ---------------------------------------------------------------------------
// GET /api/agents
// ---------------------------------------------------------------------------

app.get("/api/agents", (c) => {
  const seenIds = new Set<string>();
  const list: object[] = [];

  const pushAgent = (id: string, base: DomainAgentDef, type: string) => {
    if (seenIds.has(id)) return;
    seenIds.add(id);
    const override = customAgents.get(id);
    const def = override ?? base;
    list.push({ id, description: def.description, type, params: def.params, tools: def.tools, isCustomized: !!override });
  };

  for (const [id, def] of systemAgentDefs) pushAgent(id, def, "system");
  for (const [id, def] of agentRegistry) pushAgent(id, def, "domain");
  for (const [id, def] of customAgents) {
    if (!seenIds.has(id)) {
      seenIds.add(id);
      list.push({ id, description: def.description, type: "custom", params: def.params, tools: def.tools, isCustomized: true });
    }
  }

  return c.json(list);
});

// ---------------------------------------------------------------------------
// GET /api/agents/:id
// ---------------------------------------------------------------------------

app.get("/api/agents/:id", (c) => {
  const id = c.req.param("id");
  const def = customAgents.get(id) ?? agentRegistry.get(id) ?? systemAgentDefs.get(id);
  if (!def) return c.json({ error: "Not found" }, 404);
  return c.json(def);
});

// ---------------------------------------------------------------------------
// PUT /api/agents/:id
// ---------------------------------------------------------------------------

app.put("/api/agents/:id", async (c) => {
  const id = c.req.param("id");
  const body = await c.req.json<Partial<DomainAgentDef>>();
  const base = customAgents.get(id) ?? agentRegistry.get(id) ?? systemAgentDefs.get(id) ?? {
    id, description: "", systemPrompt: "", tools: [], params: [],
  };
  const updated: DomainAgentDef = { ...base, ...body, id };
  customAgents.set(id, updated);
  if (agentRegistry.has(id)) agentRegistry.set(id, updated);
  return c.json(updated);
});

// ---------------------------------------------------------------------------
// GET /api/tools
// ---------------------------------------------------------------------------

app.get("/api/tools", (c) => {
  return c.json(getAllToolNames());
});

// ---------------------------------------------------------------------------
// VFS endpoints
// ---------------------------------------------------------------------------

app.post("/api/vfs/list", async (c) => {
  const { path } = await c.req.json<{ path: string }>();
  const result = await vfsTools[0].execute("", { path }, undefined);
  return c.json({ entries: result.details });
});

app.post("/api/vfs/read", async (c) => {
  const { path } = await c.req.json<{ path: string }>();
  const result = await vfsTools[1].execute("", { path }, undefined);
  return c.json({
    content: (result.content[0] as any)?.text ?? "",
    error: (result as any).isError ?? false,
  });
});

// ---------------------------------------------------------------------------
// Memory endpoints
// ---------------------------------------------------------------------------

app.get("/api/memory", (c) => {
  const entries: Record<string, string> = {};
  memoryStore.forEach((v, k) => { entries[k] = v; });
  return c.json(entries);
});

app.post("/api/memory/save", async (c) => {
  const { key, value } = await c.req.json<{ key: string; value: string }>();
  await memoryTools[0].execute("", { key, value }, undefined);
  return c.json({ ok: true });
});

app.post("/api/memory/recall", async (c) => {
  const { key } = await c.req.json<{ key: string }>();
  const result = await memoryTools[1].execute("", { key }, undefined);
  return c.json({ value: result.details });
});

app.delete("/api/memory/:key", (c) => {
  const key = c.req.param("key");
  memoryStore.delete(key);
  saveMemory(memoryStore);
  return c.json({ ok: true });
});
