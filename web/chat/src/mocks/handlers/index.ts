import { realChat } from "config";
import { meHandlers } from "./me";
import { chatHandlers } from "./chats";
import { chatFilesHandlers } from "./chatFiles";
import { resourceHandlers } from "./resources";
import { agentsHandlers } from "./agents";
import { projectsHandlers } from "./projects";
import { artifactsHandlers } from "./artifacts";
import { assistantsHandlers } from "./assistants";
import { connectorsHandlers } from "./connectors";
import { filesHandlers } from "./files";
import { knowledgeHandlers } from "./knowledge";
import { notificationsHandlers } from "./notifications";
import { scheduledHandlers } from "./scheduled";
import { searchHandlers } from "./search";
import { sourcesHandlers } from "./sources";
import { streamHandlers } from "./stream";
import { tasksHandlers } from "./tasks";
import { uploadsHandlers } from "./uploads";
import { workspaceHandlers } from "./workspace";

// Area handlers (rich detail payloads) take precedence over the generic resource handlers,
// except for the list roots, where the list pages expect the `{ items }` envelope.
const LIST_ROOTS = new Set([
  "/projects",
  "/artifacts",
  "/assistants",
  "/agents",
  "/knowledge",
  "/connectors",
  "/scheduled",
  "/notifications",
]);
// The message-stream route, whatever the path parameter is called (:id, :chatId, :chat_id ...).
const MESSAGE_POST_PATH = /\/chats\/:[A-Za-z_]\w*\/messages$/;
// Chats the real backend stores (create, list, reopen, delete). With VITE_REAL_CHAT=1 they go to
// it too: the server picks a chat's id, and it answers messages only in a chat it created.
const STORED_CHAT_PATH = /\/v1\/chats(\/:[A-Za-z_]\w*)?$/;
const STORED_CHAT_METHODS = new Set(["GET", "POST", "DELETE"]);
// The composer's single-step upload: the real backend stores it in Vault's object store.
const UPLOAD_PATH = /\/uploads$/;
// Utinix Files: where those uploads are kept when the server has UTINIX_FILES on.
const FILES_PATH = /\/v1\/files(\/|$)/;
// A chat's files: the real backend stores the chat, so it attaches and reads its files too.
const CHAT_FILES_PATH = /\/chats\/:[A-Za-z_]\w*\/attachments$/;
// Knowledge: the real backend lists the collections the session's groups may read, one collection
// and its published documents, and takes files sent in for review. The rest of Knowledge is hidden
// with it (knowledgeEdits).
const KNOWLEDGE_READ_PATH = /\/v1\/knowledge(\/:[A-Za-z_]\w*(\/docs)?)?$/;
const KNOWLEDGE_REVIEW_PATH = /\/v1\/knowledge\/:[A-Za-z_]\w*\/(docs\\:suggest|review\/.+)$/;
const isRealKnowledge = (info: { method?: string; path?: unknown }): boolean =>
  realChat &&
  typeof info.path === "string" &&
  ((info.method === "GET" && KNOWLEDGE_READ_PATH.test(info.path)) || KNOWLEDGE_REVIEW_PATH.test(info.path));
const areaHandlers = [
  ...meHandlers,
  ...chatHandlers,
  ...chatFilesHandlers,
  ...agentsHandlers,
  ...projectsHandlers,
  ...artifactsHandlers,
  ...assistantsHandlers,
  ...connectorsHandlers,
  ...filesHandlers,
  ...knowledgeHandlers,
  ...notificationsHandlers,
  ...scheduledHandlers,
  ...searchHandlers,
  ...sourcesHandlers,
  ...streamHandlers,
  ...tasksHandlers,
  ...uploadsHandlers,
  ...workspaceHandlers,
].filter((h) => {
  const info = h.info as { method?: string; path?: unknown };
  // Let the real backend serve the message stream when VITE_REAL_CHAT=1.
  if (realChat && info.method === "POST" && typeof info.path === "string" && MESSAGE_POST_PATH.test(info.path)) {
    return false;
  }
  if (
    realChat &&
    typeof info.path === "string" &&
    STORED_CHAT_METHODS.has(info.method ?? "") &&
    STORED_CHAT_PATH.test(info.path)
  ) {
    return false;
  }
  if (realChat && info.method === "POST" && typeof info.path === "string" && UPLOAD_PATH.test(info.path)) {
    return false;
  }
  if (realChat && typeof info.path === "string" && (FILES_PATH.test(info.path) || CHAT_FILES_PATH.test(info.path))) {
    return false;
  }
  if (isRealKnowledge(info)) return false;
  if (info.method !== "GET" || typeof info.path !== "string") return true;
  return !LIST_ROOTS.has(info.path.replace(/^.*\/api\/v1/, "").replace(/^\/api\/v1/, ""));
});

export const handlers = [
  ...areaHandlers,
  ...resourceHandlers.filter((h) => !isRealKnowledge(h.info as { method?: string; path?: unknown })),
];
