/**
 * MCP mode — exposes the playground tool surface as an MCP server over stdio.
 *
 * Start with:  npm run mcp
 *   or with an API key:  GOOGLE_API_KEY=<key> npm run mcp
 *
 * Connect from Cursor (.cursor/mcp.json):
 *   {
 *     "mcpServers": {
 *       "ai-trainer-playground": {
 *         "command": "node",
 *         "args": [
 *           "C:\\<path>\\playground\\node_modules\\tsx\\dist\\cli.mjs",
 *           "C:\\<path>\\playground\\src\\mcp_server.ts"
 *         ],
 *         "env": { "GOOGLE_API_KEY": "<your-key>" }
 *       }
 *     }
 *   }
 *
 * Tools exposed:
 *   - All tools from ALL_TOOLS (built-in VFS + memory + generated domain tools)
 *   - run_llm: send a prompt to Gemini and get a text completion (requires GOOGLE_API_KEY)
 */

import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { GoogleGenerativeAI, SchemaType } from "@google/generative-ai";
import { z } from "zod";
import { ALL_TOOLS } from "./agents/domain_agents/index.js";

// ---------------------------------------------------------------------------
// Schema conversion — TypeBox TObject → Zod shape
// All playground tools use Type.Object({ key: Type.String({ description }) })
// so a simple property walk is sufficient.
// ---------------------------------------------------------------------------

type ZodShape = Record<string, z.ZodTypeAny>;

function typboxToZodShape(schema: Record<string, any>): ZodShape {
  const shape: ZodShape = {};
  const properties: Record<string, any> = schema.properties ?? {};
  const required: string[] = schema.required ?? [];

  for (const [key, val] of Object.entries(properties)) {
    const desc: string | undefined = val.description;
    let field: z.ZodTypeAny = z.string();
    if (desc) field = (field as z.ZodString).describe(desc);
    if (!required.includes(key)) field = field.optional();
    shape[key] = field;
  }
  return shape;
}

// ---------------------------------------------------------------------------
// Build MCP server
// ---------------------------------------------------------------------------

const GEMINI_API_KEY = process.env.GOOGLE_API_KEY ?? "";
const GEMINI_MODEL = process.env.GEMINI_MODEL ?? "gemini-2.5-flash";

const server = new McpServer({
  name: "ai-trainer-playground",
  version: "0.1.0",
});

// Register all playground tools (VFS, memory, generated domain tools)
for (const tool of Object.values(ALL_TOOLS)) {
  const shape = typboxToZodShape(tool.parameters as Record<string, any>);

  server.tool(
    tool.name,
    tool.description,
    shape,
    async (params: Record<string, unknown>) => {
      const result = await tool.execute("", params as any, undefined as any);
      return { content: result.content as any };
    }
  );
}

// ---------------------------------------------------------------------------
// run_llm — agentic Gemini session with access to ALL_TOOLS.
//
// Runs a prompt-→-tool-call-→-result loop (max 10 iterations) so the LLM
// can autonomously read VFS files and call domain tools, exactly as a learner
// would interact with a domain agent in the playground web UI.
//
// The API key is read from GOOGLE_API_KEY at server startup.
// ---------------------------------------------------------------------------

/** Convert a TypeBox TObject schema to a Gemini FunctionDeclaration. */
function toFunctionDeclaration(tool: { name: string; description: string; parameters: Record<string, any> }) {
  const props: Record<string, { type: SchemaType; description: string }> = {};
  for (const [key, val] of Object.entries(tool.parameters.properties ?? {})) {
    const v = val as any;
    props[key] = {
      type: SchemaType.STRING,
      description: v.description ?? "",
    };
  }
  return {
    name: tool.name,
    description: tool.description,
    parameters: {
      type: SchemaType.OBJECT,
      properties: props,
      required: (tool.parameters.required ?? []) as string[],
    },
  };
}

server.tool(
  "run_llm",
  "Run an agentic LLM session (up to 10 tool-call iterations) with access to all playground tools " +
  "(list_files, read_file, memory, and any generated domain tools). " +
  "Use this to execute exercise steps that say 'ask the AI to...' — the LLM will call tools autonomously.",
  {
    prompt: z.string().describe(
      "The task or question to send to the LLM, written as a learner would type it in the chat."
    ),
    temperature: z.number().min(0).max(2).optional().describe(
      "Sampling temperature (0.0 = deterministic, 1.0 = creative). Defaults to 0.7."
    ),
  },
  async (params) => {
    if (!GEMINI_API_KEY) {
      return {
        content: [{
          type: "text" as const,
          text: "Error: GOOGLE_API_KEY is not set.\n" +
                "Set it in your .cursor/mcp.json under \"env\": { \"GOOGLE_API_KEY\": \"<key>\" }",
        }],
        isError: true,
      };
    }

    try {
      // Cast to any: the SDK's Schema union is overly strict for simple string-property tools.
      const functionDeclarations = Object.values(ALL_TOOLS).map(
        (t) => toFunctionDeclaration(t as any)
      ) as any;

      const genAI = new GoogleGenerativeAI(GEMINI_API_KEY);
      const model = genAI.getGenerativeModel({
        model: GEMINI_MODEL,
        tools: [{ functionDeclarations }],
        generationConfig: { temperature: params.temperature ?? 0.7 },
      });

      const chat = model.startChat();
      let response = await chat.sendMessage(params.prompt);

      for (let iter = 0; iter < 10; iter++) {
        const calls = response.response.functionCalls();
        if (!calls?.length) break;

        const toolResults = await Promise.all(
          calls.map(async (fc) => {
            const tool = ALL_TOOLS[fc.name];
            if (!tool) {
              return { functionResponse: { name: fc.name, response: { error: `Unknown tool: ${fc.name}` } } };
            }
            try {
              const result = await tool.execute("", fc.args as any, undefined as any);
              const text = (result.content[0] as any)?.text ?? "";
              return { functionResponse: { name: fc.name, response: { result: text } } };
            } catch (e: any) {
              return { functionResponse: { name: fc.name, response: { error: e?.message ?? String(e) } } };
            }
          })
        );

        response = await chat.sendMessage(toolResults);
      }

      const text = response.response.text();
      return { content: [{ type: "text" as const, text }] };
    } catch (err: any) {
      return {
        content: [{ type: "text" as const, text: `Gemini error: ${err?.message ?? String(err)}` }],
        isError: true,
      };
    }
  }
);

// ---------------------------------------------------------------------------
// Connect via stdio
// ---------------------------------------------------------------------------

const transport = new StdioServerTransport();
await server.connect(transport);

const toolNames = [...Object.keys(ALL_TOOLS), "run_llm"];
console.error(
  `[ai-trainer-playground MCP] serving ${toolNames.length} tools: ${toolNames.join(", ")}`
);
if (!GEMINI_API_KEY) {
  console.error(
    "[ai-trainer-playground MCP] Warning: GOOGLE_API_KEY not set — run_llm will return errors."
  );
}
