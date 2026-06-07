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
function typboxToZodShape(schema) {
    const shape = {};
    const properties = schema.properties ?? {};
    const required = schema.required ?? [];
    for (const [key, val] of Object.entries(properties)) {
        const desc = val.description;
        let field = z.string();
        if (desc)
            field = field.describe(desc);
        if (!required.includes(key))
            field = field.optional();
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
    const shape = typboxToZodShape(tool.parameters);
    server.tool(tool.name, tool.description, shape, async (params) => {
        const result = await tool.execute("", params, undefined);
        return { content: result.content };
    });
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
function toFunctionDeclaration(tool) {
    const props = {};
    for (const [key, val] of Object.entries(tool.parameters.properties ?? {})) {
        const v = val;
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
            required: (tool.parameters.required ?? []),
        },
    };
}
server.tool("run_llm", "Run an agentic LLM session (up to 10 tool-call iterations) with access to all playground tools " +
    "(list_files, read_file, memory, and any generated domain tools). " +
    "Use this to execute exercise steps that say 'ask the AI to...' — the LLM will call tools autonomously.", {
    prompt: z.string().describe("The task or question to send to the LLM, written as a learner would type it in the chat."),
    temperature: z.number().min(0).max(2).optional().describe("Sampling temperature (0.0 = deterministic, 1.0 = creative). Defaults to 0.7."),
}, async (params) => {
    if (!GEMINI_API_KEY) {
        return {
            content: [{
                    type: "text",
                    text: "Error: GOOGLE_API_KEY is not set.\n" +
                        "Set it in your .cursor/mcp.json under \"env\": { \"GOOGLE_API_KEY\": \"<key>\" }",
                }],
            isError: true,
        };
    }
    try {
        // Cast to any: the SDK's Schema union is overly strict for simple string-property tools.
        const functionDeclarations = Object.values(ALL_TOOLS).map((t) => toFunctionDeclaration(t));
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
            if (!calls?.length)
                break;
            const toolResults = await Promise.all(calls.map(async (fc) => {
                const tool = ALL_TOOLS[fc.name];
                if (!tool) {
                    return { functionResponse: { name: fc.name, response: { error: `Unknown tool: ${fc.name}` } } };
                }
                try {
                    const result = await tool.execute("", fc.args, undefined);
                    const text = result.content[0]?.text ?? "";
                    return { functionResponse: { name: fc.name, response: { result: text } } };
                }
                catch (e) {
                    return { functionResponse: { name: fc.name, response: { error: e?.message ?? String(e) } } };
                }
            }));
            response = await chat.sendMessage(toolResults);
        }
        const text = response.response.text();
        return { content: [{ type: "text", text }] };
    }
    catch (err) {
        return {
            content: [{ type: "text", text: `Gemini error: ${err?.message ?? String(err)}` }],
            isError: true,
        };
    }
});
// ---------------------------------------------------------------------------
// Connect via stdio
// ---------------------------------------------------------------------------
const transport = new StdioServerTransport();
await server.connect(transport);
const toolNames = [...Object.keys(ALL_TOOLS), "run_llm"];
console.error(`[ai-trainer-playground MCP] serving ${toolNames.length} tools: ${toolNames.join(", ")}`);
if (!GEMINI_API_KEY) {
    console.error("[ai-trainer-playground MCP] Warning: GOOGLE_API_KEY not set — run_llm will return errors.");
}
