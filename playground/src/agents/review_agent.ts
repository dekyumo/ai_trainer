/**
 * Plan/Build/Review agent.
 *
 * Runs an internal plan → build → self-review cycle before delivering
 * its final output. Access to VFS tools and memory tools.
 */

import { Agent } from "@mariozechner/pi-agent-core";
import { getModel, streamSimple } from "@mariozechner/pi-ai";
import { vfsTools } from "../tools/vfs.js";
import { memoryTools } from "../tools/memory.js";
import { trimContext } from "./shared.js";

export const REVIEW_SYSTEM_PROMPT = `You are a Plan/Build/Review agent. You solve tasks methodically:

1. PLAN — Write a numbered plan before doing anything else.
2. BUILD — Execute each step of your plan, using tools where appropriate.
3. REVIEW — Critique your own output: is it accurate? complete? well-structured?
   If not, revise before delivering the final answer.

Always end with a clearly formatted final answer or artefact.
You have access to the virtual filesystem (list_files, read_file) and memory tools.`;

export function createReviewAgent(apiKey: string, modelId = "gemini-2.5-flash-lite", temperature = 1.0): Agent {
  const model = getModel("google", modelId as any);
  return new Agent({
    initialState: {
      systemPrompt: REVIEW_SYSTEM_PROMPT,
      model,
      tools: [...vfsTools, ...memoryTools],
    },
    streamFn: (m, ctx, opts) => streamSimple(m, ctx, { ...opts, apiKey, temperature }),
    transformContext: trimContext(),
    convertToLlm: (msgs) =>
      msgs.filter(
        (m): m is any =>
          "role" in m &&
          ["user", "assistant", "toolResult"].includes((m as any).role)
      ),
  });
}
