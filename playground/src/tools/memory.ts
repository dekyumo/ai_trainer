/**
 * Simple key-value memory tools.
 *
 * Backed by an in-process Map (persisted to memory.json on disk for
 * durability across server restarts). Exposed to LLM agents as three tools:
 *   save_memory(key, value)
 *   recall_memory(key)
 *   list_memories()
 *
 * Intentionally simple — no embeddings, no automatic retrieval.
 * The learner controls what gets saved and when, which is itself a
 * context-engineering lesson.
 */

import { Type } from "@mariozechner/pi-ai";
import type { AgentTool } from "@mariozechner/pi-agent-core";
import { existsSync, readFileSync, writeFileSync } from "fs";
import { join, dirname } from "path";
import { fileURLToPath } from "url";

const __dirname = dirname(fileURLToPath(import.meta.url));

// Cloud Functions filesystem is read-only except /tmp; detect via FUNCTION_NAME
// (set by Firebase Functions v1) or K_SERVICE (Cloud Run / Functions v2).
const IS_CLOUD = !!(process.env.FUNCTION_NAME || process.env.K_SERVICE);
const MEMORY_FILE = IS_CLOUD
  ? "/tmp/memory.json"
  : join(__dirname, "../../memory.json");

// ---------------------------------------------------------------------------
// Persistence
// ---------------------------------------------------------------------------

function loadMemory(): Map<string, string> {
  if (existsSync(MEMORY_FILE)) {
    try {
      const raw = JSON.parse(readFileSync(MEMORY_FILE, "utf-8"));
      return new Map(Object.entries(raw));
    } catch {
      // corrupt file → start fresh
    }
  }
  return new Map();
}

export function saveMemory(store: Map<string, string>): void {
  const obj: Record<string, string> = {};
  store.forEach((v, k) => { obj[k] = v; });
  try {
    writeFileSync(MEMORY_FILE, JSON.stringify(obj, null, 2), "utf-8");
  } catch {
    // Silently skip — read-only filesystem (unexpected environment)
  }
}

export const memoryStore = loadMemory();

// ---------------------------------------------------------------------------
// Tools
// ---------------------------------------------------------------------------

const saveSchema = Type.Object({
  key: Type.String({ description: "Memory key, e.g. 'learner_goal' or 'last_sensor_anomaly'" }),
  value: Type.String({ description: "Value to store (plain text)" }),
});

export const saveMemoryTool: AgentTool<typeof saveSchema> = {
  name: "save_memory",
  label: "Save Memory",
  description: "Save a named fact to persistent memory. Overwrites existing value for the same key.",
  parameters: saveSchema,
  execute: async (_id, params) => {
    memoryStore.set(params.key, params.value);
    saveMemory(memoryStore);
    return {
      content: [{ type: "text", text: `Saved: "${params.key}" = "${params.value}"` }],
      details: { key: params.key, value: params.value },
    };
  },
};

const recallSchema = Type.Object({
  key: Type.String({ description: "Memory key to retrieve" }),
});

export const recallMemoryTool: AgentTool<typeof recallSchema> = {
  name: "recall_memory",
  label: "Recall Memory",
  description: "Retrieve a previously saved memory by key.",
  parameters: recallSchema,
  execute: async (_id, params) => {
    const value = memoryStore.get(params.key);
    const text = value !== undefined
      ? `"${params.key}" = "${value}"`
      : `No memory found for key: "${params.key}"`;
    return { content: [{ type: "text", text }], details: value ?? null };
  },
};

const listSchema = Type.Object({});

export const listMemoriesTool: AgentTool<typeof listSchema> = {
  name: "list_memories",
  label: "List Memories",
  description: "List all saved memory keys.",
  parameters: listSchema,
  execute: async () => {
    const keys = Array.from(memoryStore.keys());
    const text = keys.length ? keys.join("\n") : "(no memories saved yet)";
    return { content: [{ type: "text", text }], details: keys };
  },
};

export const memoryTools = [saveMemoryTool, recallMemoryTool, listMemoriesTool] as const;
