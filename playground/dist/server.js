/**
 * AI Trainer Playground — local dev server
 *
 * Wraps the shared Hono app (src/app.ts) with static file serving and
 * starts a Node.js HTTP server. For Firebase deployment see
 * src/firebase_function.ts.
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
import { serve } from "@hono/node-server";
import { serveStatic } from "@hono/node-server/serve-static";
import { existsSync, readFileSync } from "fs";
import { join, dirname } from "path";
import { fileURLToPath } from "url";
import { app, agentRegistry, MODEL_ID } from "./app.js";
const __dirname = dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.env.PORT ?? 3000);
// Static assets + HTML (local dev only — Firebase Hosting serves these in production)
app.use("/assets/*", serveStatic({ root: join(__dirname, "client") }));
app.get("/*", async (c) => {
    const htmlPath = join(__dirname, "client/index.html");
    if (existsSync(htmlPath)) {
        return c.html(readFileSync(htmlPath, "utf-8"));
    }
    return c.text("Client not found — run the build or check src/client/index.html", 404);
});
serve({ fetch: app.fetch, port: PORT }, () => {
    console.log(`AI Trainer Playground running at http://localhost:${PORT}`);
    console.log(`Model: ${MODEL_ID}`);
    console.log(`Agents: overlord, review, ${[...agentRegistry.keys()].join(", ")}`);
});
