/**
 * Domain agent factory.
 *
 * Creates an Agent from a learner-defined DomainAgentDef.
 * The agent's system prompt is written by the learner; context_vars
 * passed at launch time are injected as named variables.
 *
 * Domain agents have access to whatever tools the def specifies
 * (currently "list_files", "read_file" from VFS).
 */

import { Agent } from "@mariozechner/pi-agent-core";
import { getModel, streamSimple } from "@mariozechner/pi-ai";
import type { AgentTool } from "@mariozechner/pi-agent-core";
import { vfsTools } from "../../tools/vfs.js";
import { memoryTools } from "../../tools/memory.js";
import { GENERATED_TOOLS } from "../../generated/tools/index.js";
import type { DomainAgentDef } from "../overlord_agent.js";
import { trimContext } from "../shared.js";

const BUILT_IN_TOOLS: Record<string, AgentTool<any>> = {
  list_files: vfsTools[0],
  read_file: vfsTools[1],
  save_memory: memoryTools[0],
  recall_memory: memoryTools[1],
  list_memories: memoryTools[2],
};

// Merge generated tools in; generated tools take precedence if names collide
export const ALL_TOOLS: Record<string, AgentTool<any>> = {
  ...BUILT_IN_TOOLS,
  ...Object.fromEntries(GENERATED_TOOLS.map((t) => [t.name, t])),
};

export function getAllToolNames(): string[] {
  return Object.keys(ALL_TOOLS);
}

export function createDomainAgent(
  def: DomainAgentDef,
  contextVars: Record<string, string>,
  apiKey: string,
  modelId = "gemini-2.5-flash-lite",
  temperature = 1.0
): Agent {
  // Inject context variables into the system prompt
  let systemPrompt = def.systemPrompt;
  for (const [key, value] of Object.entries(contextVars)) {
    systemPrompt = systemPrompt.replace(`{${key}}`, value);
  }

  // Add a vars block if there are context variables
  if (Object.keys(contextVars).length > 0) {
    const varsBlock = Object.entries(contextVars)
      .map(([k, v]) => `${k}: ${v}`)
      .join("\n");
    systemPrompt = `${systemPrompt}\n\nCurrent context:\n${varsBlock}`;
  }

  const tools = def.tools
    .map((name) => ALL_TOOLS[name])
    .filter(Boolean) as AgentTool<any>[];

  const model = getModel("google", modelId as any);

  return new Agent({
    initialState: {
      systemPrompt,
      model,
      tools,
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

/**
 * Default system prompts for the built-in milling domain agents.
 * These are overridden when a playground_manifest.json provides custom prompts.
 */
export const DEFAULT_DOMAIN_AGENT_PROMPTS: Record<string, string> = {
  sensor_agent: `You are a milling sensor data analyst. Your job is to retrieve and analyse
sensor data from the virtual flour mill filesystem.

When asked about a metric, use read_file or list_files to get the relevant CSV data,
then analyse it to answer the question. Be precise with numbers and units.
Highlight any anomalies or values outside normal operating ranges.

Normal operating ranges:
- Temperature: 70–76 °C
- Moisture: 13.5–15.0 %
- Particle size: 175–185 μm
- Throughput: 4100–4300 kg/h

Your current task context: metric={metric}, time_range={time_range}`,

  contract_agent: `You are a contract specialist for wheat procurement at a flour mill.
You help draft, review, and summarise supplier contracts.

Use read_file to examine existing contracts as templates. Apply professional contract
language appropriate for the Thai food industry. Flag any unusual terms.

Your current task context: supplier_name={supplier_name}, contract_type={contract_type}`,

  qc_agent: `You are a Quality Control analyst at a flour mill.
You analyse QC batch reports and flag batches that fall outside specification.

Use read_file or list_files to access QC report files. Be precise and methodical.
Clearly state PASS/FAIL for each parameter and give a final batch decision.

Your current task context: batch_id={batch_id}, spec={spec}`,
};
