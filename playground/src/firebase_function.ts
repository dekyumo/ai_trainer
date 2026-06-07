/**
 * Firebase Cloud Function entry point — wraps the Hono app as an HTTPS function.
 *
 * Deployed via:  npm run deploy:firebase
 *
 * The function is named "api" and is reachable at:
 *   https://<region>-<project>.cloudfunctions.net/api
 *
 * Firebase Hosting rewrites /api/** to this function (see firebase.json), so
 * the client always calls relative /api/... URLs regardless of environment.
 *
 * SSE streaming (/api/chat) works through Firebase Hosting rewrites because
 * Firebase passes text/event-stream responses without buffering.
 *
 * Memory persistence note: Cloud Functions instances can be recycled between
 * requests, so the in-memory session store and memory.json are not durable.
 * Memories are written to /tmp/memory.json within a function instance and
 * are lost when the instance is cold-started. This is acceptable for a
 * learner playground; for persistence across sessions use Firebase Firestore.
 */

import * as functionsV1 from "firebase-functions/v1";
import { getRequestListener } from "@hono/node-server";
import { app } from "./app.js";

// Firebase Hosting rewrites /api/** to this function with the path preserved,
// so the Hono app receives /api/... routes exactly as the client sends them.
const handler = getRequestListener(app.fetch);

export const api = functionsV1
  .runWith({ timeoutSeconds: 300, memory: "512MB" })
  .https.onRequest(handler);
