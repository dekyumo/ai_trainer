/**
 * Overlord agent — the top-level orchestrator.
 *
 * Has a launch_subagent tool that spawns domain agents by id.
 * Domain agents are looked up from the registry and run to completion,
 * with their final response returned as a tool result.
 */

import { Agent } from "@mariozechner/pi-agent-core";
import { Type, getModel, streamSimple } from "@mariozechner/pi-ai";
import type { AgentTool } from "@mariozechner/pi-agent-core";
import { memoryTools } from "../tools/memory.js";
import { trimContext } from "./shared.js";

export interface DomainAgentDef {
  id: string;
  description: string;
  systemPrompt: string;
  params: Array<{ name: string; description: string }>;
  tools: string[];
}

export const OVERLORD_SYSTEM_PROMPT = `You are the Overlord agent — a meta-agent that coordinates other specialised agents.

Your role:
- Understand the user's high-level goal
- Break it down and delegate tasks to the right sub-agents using launch_subagent
- Synthesise their outputs into a coherent final answer
- Use save_memory / recall_memory to track important information across turns

Available sub-agents are described in your launch_subagent tool. Prefer delegating to them
rather than answering directly when the task matches their domain.`;

export function createOverlordAgent(
  domainAgentDefs: DomainAgentDef[],
  runDomainAgent: (id: string, contextVars: Record<string, string>, task: string) => Promise<string>,
  apiKey: string,
  modelId: string = "gemini-2.5-flash-lite",
  temperature = 1.0
): Agent {
  // Build launch_subagent tool dynamically based on available domain agents
  const agentDescriptions = domainAgentDefs
    .map(
      (d) =>
        `- ${d.id}: ${d.description}` +
        (d.params.length > 0
          ? ` (params: ${d.params.map((p) => p.name).join(", ")})`
          : "")
    )
    .join("\n");

  const launchSchema = Type.Object({
    agent_id: Type.String({
      description: `ID of the sub-agent to launch. Available:\n${agentDescriptions}`,
    }),
    task: Type.String({
      description: "The task description to give the sub-agent",
    }),
    context_vars: Type.Optional(
      Type.Record(
        Type.String(),
        Type.String(),
        { description: "Named context variables injected into the sub-agent's prompt" }
      )
    ),
  });

  const launchSubagentTool: AgentTool<typeof launchSchema> = {
    name: "launch_subagent",
    label: "Launch Sub-agent",
    description: "Launch a specialised sub-agent to handle a task. Returns the sub-agent's response.",
    parameters: launchSchema,
    execute: async (_id, params) => {
      const { agent_id, task, context_vars = {} } = params;
      const def = domainAgentDefs.find((d) => d.id === agent_id);
      if (!def) {
        return {
          content: [{ type: "text", text: `Unknown agent id: ${agent_id}` }],
          details: null,
          isError: true,
        };
      }
      const result = await runDomainAgent(agent_id, context_vars, task);
      return {
        content: [{ type: "text", text: result }],
        details: { agent_id, task, result },
      };
    },
  };

  const model = getModel("google", modelId as any);

  const agent = new Agent({
    initialState: {
      systemPrompt: OVERLORD_SYSTEM_PROMPT,
      model,
      tools: [launchSubagentTool, ...memoryTools],
    },
    streamFn: (m, ctx, opts) =>
      streamSimple(m, ctx, { ...opts, apiKey, temperature }),
    transformContext: trimContext(),
    convertToLlm: (msgs) =>
      msgs.filter(
        (m): m is any =>
          "role" in m &&
          ["user", "assistant", "toolResult"].includes((m as any).role)
      ),
  });

  return agent;
}
