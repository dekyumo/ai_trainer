/**
 * AI Trainer Playground — Hono backend
 *
 * Endpoints:
 *   POST /api/chat          — stream a response from an agent
 *   GET  /api/agents        — list available agents
 *   GET  /api/agents/:id    — get agent definition
 *   PUT  /api/agents/:id    — upsert a learner-defined domain agent prompt
 *   GET  /api/vfs           — list VFS root
 *   POST /api/vfs/list      — list_files at a path
 *   POST /api/vfs/read      — read_file at a path
 *   GET  /api/memory        — list all memories
 *   POST /api/memory/save   — save a memory
 *   POST /api/memory/recall — recall a memory
 *   DELETE /api/memory/:key — delete a memory
 *   GET  /                  — serve client HTML
 */

import { Hono } from "hono";
import { serve } from "@hono/node-server";
import { serveStatic } from "@hono/node-server/serve-static";
import { stream as honoStream } from "hono/streaming";
import { Agent } from "@mariozechner/pi-agent-core";
import { getModel, streamSimple } from "@mariozechner/pi-ai";
import { vfsTools } from "./tools/vfs.js";
import { memoryStore } from "./tools/memory.js";
import { memoryTools } from "./tools/memory.js";
import { domainAgentDefs } from "./agents/registry.js";
import { createOverlordAgent } from "./agents/overlord_agent.js";
import { createReviewAgent } from "./agents/review_agent.js";
import { createDomainAgent, DEFAULT_DOMAIN_AGENT_PROMPTS } from "./agents/domain_agents/index.js";
import type { DomainAgentDef } from "./agents/overlord_agent.js";
import { existsSync, readFileSync, writeFileSync } from "fs";
import { dirname, join } from "path";
import { fileURLToPath } from "url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.PORT ?? 3000);
const OPENAI_API_KEY = process.env.OPENAI_API_KEY ?? "";
const MODEL_ID = process.env.OPENAI_MODEL ?? "gpt-4o";

if (!OPENAI_API_KEY) {
  console.error("Error: OPENAI_API_KEY environment variable is not set.");
  process.exit(1);
}

// ---------------------------------------------------------------------------
// Mutable domain agent registry (learners can modify prompts at runtime)
// ---------------------------------------------------------------------------

const agentRegistry = new Map<string, DomainAgentDef>(
  domainAgentDefs.map((d) => [d.id, d])
);

// ---------------------------------------------------------------------------
// Run a domain agent to completion and return its final text response
// ---------------------------------------------------------------------------

async function runDomainAgent(
  agentId: string,
  contextVars: Record<string, string>,
  task: string
): Promise<string> {
  const def = agentRegistry.get(agentId);
  if (!def) return `Unknown agent: ${agentId}`;

  const agent = createDomainAgent(def, contextVars, OPENAI_API_KEY, MODEL_ID);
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
}

// ---------------------------------------------------------------------------
// App
// ---------------------------------------------------------------------------

const app = new Hono();

// Serve client static files
app.use("/assets/*", serveStatic({ root: join(__dirname, "client") }));

// ---------------------------------------------------------------------------
// POST /api/chat  — SSE stream from an agent
// ---------------------------------------------------------------------------

app.post("/api/chat", async (c) => {
  const body = await c.req.json<{
    agent_id: string;
    message: string;
    session_id?: string;
  }>();

  const { agent_id, message } = body;
  let agent: Agent;

  if (agent_id === "overlord") {
    agent = createOverlordAgent(
      Array.from(agentRegistry.values()),
      runDomainAgent,
      OPENAI_API_KEY,
      MODEL_ID
    );
  } else if (agent_id === "review") {
    agent = createReviewAgent(OPENAI_API_KEY, MODEL_ID);
  } else {
    const def = agentRegistry.get(agent_id);
    if (!def) return c.json({ error: `Unknown agent: ${agent_id}` }, 404);
    agent = createDomainAgent(def, {}, OPENAI_API_KEY, MODEL_ID);
  }

  // SSE stream
  c.header("Content-Type", "text/event-stream");
  c.header("Cache-Control", "no-cache");
  c.header("Connection", "keep-alive");

  return honoStream(c, async (stream) => {
    const send = (data: object) =>
      stream.write(`data: ${JSON.stringify(data)}\n\n`);

    agent.subscribe(async (event) => {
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
    }
  });
});

// ---------------------------------------------------------------------------
// GET /api/agents
// ---------------------------------------------------------------------------

app.get("/api/agents", (c) => {
  const list = [
    { id: "overlord", description: "Orchestrator — delegates to specialised sub-agents", type: "default" },
    { id: "review", description: "Plan/Build/Review — methodical problem solver", type: "default" },
    ...Array.from(agentRegistry.values()).map((d) => ({
      id: d.id,
      description: d.description,
      type: "domain",
      params: d.params,
      tools: d.tools,
    })),
  ];
  return c.json(list);
});

// ---------------------------------------------------------------------------
// GET /api/agents/:id
// ---------------------------------------------------------------------------

app.get("/api/agents/:id", (c) => {
  const id = c.req.param("id");
  const def = agentRegistry.get(id);
  if (!def) return c.json({ error: "Not found" }, 404);
  return c.json(def);
});

// ---------------------------------------------------------------------------
// PUT /api/agents/:id  — update or create a domain agent
// ---------------------------------------------------------------------------

app.put("/api/agents/:id", async (c) => {
  const id = c.req.param("id");
  const body = await c.req.json<Partial<DomainAgentDef>>();
  const existing = agentRegistry.get(id) ?? {
    id,
    description: "",
    systemPrompt: "",
    tools: [],
    params: [],
  };
  const updated: DomainAgentDef = { ...existing, ...body, id };
  agentRegistry.set(id, updated);
  return c.json(updated);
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
  const obj: Record<string, string> = {};
  memoryStore.forEach((v, k) => { obj[k] = v; });
  writeFileSync(
    join(__dirname, "../memory.json"),
    JSON.stringify(obj, null, 2),
    "utf-8"
  );
  return c.json({ ok: true });
});

// ---------------------------------------------------------------------------
// Serve client HTML
// ---------------------------------------------------------------------------

app.get("/*", async (c) => {
  const htmlPath = join(__dirname, "client/index.html");
  if (existsSync(htmlPath)) {
    return c.html(readFileSync(htmlPath, "utf-8"));
  }
  return c.text("Client not found — run the build or check src/client/index.html", 404);
});

// ---------------------------------------------------------------------------
// Start server
// ---------------------------------------------------------------------------

serve({ fetch: app.fetch, port: PORT }, () => {
  console.log(`AI Trainer Playground running at http://localhost:${PORT}`);
  console.log(`Model: ${MODEL_ID}`);
  console.log(`Agents: overlord, review, ${[...agentRegistry.keys()].join(", ")}`);
});
