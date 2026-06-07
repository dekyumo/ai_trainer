import { Agent } from "@mariozechner/pi-agent-core";
import { getModel, streamSimple } from "@mariozechner/pi-ai";
import { ALL_TOOLS } from "./domain_agents/index.js";
import { trimContext } from "./shared.js";

export const JUST_CHAT_SYSTEM_PROMPT = `You are a helpful AI assistant. Answer the user's questions clearly and concisely. You have access to a virtual filesystem and memory tools if needed.`;

export function createJustChatAgent(apiKey: string, modelId = "gemini-2.5-flash-lite", temperature = 1.0): Agent {
  const model = getModel("google", modelId as any);
  return new Agent({
    initialState: {
      systemPrompt: JUST_CHAT_SYSTEM_PROMPT,
      model,
      tools: Object.values(ALL_TOOLS),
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
