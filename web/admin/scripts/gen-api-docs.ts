// Writes the admin API reference to docs/api from the code: endpoint declarations
// (src/api/endpoints), their types (src/api/types) and the mock responses (src/mocks).
//   docs/api/README.md      conventions, errors, shared types, every endpoint at a glance
//   docs/api/<layer>.md     each endpoint's full request and response, by backend layer
//   docs/api/openapi.json   the same as an OpenAPI 3.1 draft, for code generators and Prism
// Run: pnpm docs:api
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { EndpointMeta, Layer } from "../src/api/endpoint";
import { endpoints } from "../src/api/registry";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const typesDir = join(root, "src/api/types");
const mocksDir = join(root, "src/mocks");
const outDir = join(root, "docs/api");

const LAYERS: Record<Layer, string> = {
  keystone: "Keystone: identity, sign-in, users, groups, roles and permissions",
  shield: "Shield: guardrails, personal-data masking, topic rails, decision log",
  conduit: "Conduit: AI gateway, model routing, budgets, app keys, request log",
  cortex: "Cortex: model register and origin policy",
  forge: "Forge: GPU serving, capacity and customisation (adapters)",
  weave: "Weave: assistants, agents and workflows",
  vault: "Vault: knowledge collections, documents and sensitive content",
  lens: "Lens: retrieval settings and content gaps",
  relay: "Relay: connectors, MCP servers, channels and portal automation",
  proof: "Proof: release gates, test sets, evaluation runs, red-team tests",
  pulse: "Pulse: usage, value, cost, traces, audit log, alerts, compliance",
  bedrock: "Bedrock: environment, network, updates, keys, provenance, backup",
  "converse-admin": "Converse admin: organisation settings, branding, data and privacy, notifications, admin API",
};

type Json = Record<string, unknown>;
const isObj = (v: unknown): v is Json => typeof v === "object" && v !== null && !Array.isArray(v);

// ---------------------------------------------------------------- types

interface Field { name: string; optional: boolean; type: string; doc: string }
interface Decl { name: string; params: string[]; doc: string; fields: Field[] | null; alias: string | null; source: string; common: boolean }

const decls = new Map<string, Decl>();
const docText = (raw: string | undefined) => (raw ?? "").replace(/^\s*\*\s?/gm, " ").replace(/\s+/g, " ").trim();

for (const file of readdirSync(typesDir)) {
  const src = readFileSync(join(typesDir, file), "utf8");
  const common = file === "common.ts";
  for (const m of src.matchAll(/(?:\/\*\*([^]*?)\*\/\s*)?export interface (\w+)(?:<([^>]*)>)?\s*\{([^]*?)\n\}/g)) {
    const [source, doc, name, params, body] = m;
    if (!name || body === undefined) continue;
    const fields: Field[] = [];
    let pending = "";
    for (const line of body.split("\n")) {
      const one = /^\s*\/\*\*(.*)\*\/\s*$/.exec(line);
      if (one) { pending = docText(one[1]); continue; }
      const f = /^\s*(\w+)(\?)?:\s*(.+);\s*$/.exec(line);
      if (f?.[1] && f[3]) { fields.push({ name: f[1], optional: f[2] === "?", type: f[3].trim(), doc: pending }); pending = ""; }
    }
    decls.set(name, { name, params: params ? params.split(",").map((p) => p.trim()) : [], doc: docText(doc), fields, alias: null, source: source.replace("export ", ""), common });
  }
  for (const m of src.matchAll(/(?:\/\*\*([^]*?)\*\/\s*)?export type (\w+)(?:<([^>]*)>)?\s*=\s*([^;]+);/g)) {
    const [source, doc, name, params, alias] = m;
    if (!name || !alias) continue;
    decls.set(name, { name, params: params ? params.split(",").map((p) => p.trim()) : [], doc: docText(doc), fields: null, alias: alias.trim(), source: source.replace("export ", ""), common });
  }
}

/** Splits a type expression on a separator that is not inside <> or {}. */
function splitTop(expr: string, sep = "|"): string[] {
  const out: string[] = [];
  let depth = 0;
  let cur = "";
  for (const ch of expr) {
    if (ch === "<" || ch === "{" || ch === "(") depth++;
    if (ch === ">" || ch === "}" || ch === ")") depth--;
    if (ch === sep && depth === 0) { out.push(cur.trim()); cur = ""; } else cur += ch;
  }
  out.push(cur.trim());
  return out.filter(Boolean);
}

// ---------------------------------------------------------------- OpenAPI schemas

type Schema = Json;
const components: Record<string, Schema> = {};
const unknownTypes = new Set<string>();
const ref = (name: string): Schema => ({ $ref: `#/components/schemas/${name}` });

function schema(expr: string, subst: Record<string, string> = {}): Schema {
  const e = expr.trim();
  const parts = splitTop(e);
  if (parts.length > 1) {
    if (parts.every((p) => /^".*"$/.test(p))) return { type: "string", enum: parts.map((p) => p.slice(1, -1)) };
    return { oneOf: parts.map((p) => schema(p, subst)) };
  }
  if (e.endsWith("[]")) return { type: "array", items: schema(e.slice(0, -2), subst) };
  if (/^".*"$/.test(e)) return { type: "string", const: e.slice(1, -1) };
  if (e === "string" || e === "boolean" || e === "number") return { type: e };
  const sub = subst[e];
  if (sub) return schema(sub);
  const g = /^(\w+)<(.+)>$/.exec(e);
  if (g?.[1] && g[2]) {
    if (g[1] === "Partial") return ref(component(g[2], true));
    if (g[1] === "Record") return { type: "object", additionalProperties: schema(splitTop(g[2], ",")[1] ?? "string") };
    return ref(component(g[1], false, g[2]));
  }
  return ref(component(e));
}

/** Adds a named type (or a Partial / generic instance of it) to components; returns its key. */
function component(name: string, partial = false, arg?: string): string {
  const key = partial ? `${name}Patch` : arg ? `${arg}${name.replace(/Response$/, "")}` : name;
  if (components[key]) return key;
  const d = decls.get(name);
  if (!d) { unknownTypes.add(name); components[key] = { type: "object" }; return key; }
  components[key] = {}; // reserve, for recursive types
  const subst: Record<string, string> = d.params[0] && arg ? { [d.params[0]]: arg } : {};
  if (d.alias) { components[key] = { ...schema(d.alias, subst), ...(d.doc ? { description: d.doc } : {}) }; return key; }
  const fields = d.fields ?? [];
  const required = partial ? [] : fields.filter((f) => !f.optional).map((f) => f.name);
  components[key] = {
    type: "object",
    ...(d.doc || partial ? { description: partial ? `Any subset of ${name}: send only the fields that change.` : d.doc } : {}),
    ...(required.length ? { required } : {}),
    properties: Object.fromEntries(fields.map((f) => [f.name, { ...schema(f.type, subst), ...(f.doc ? { description: f.doc } : {}) }])),
  };
  return key;
}

// ---------------------------------------------------------------- example data

function readMock(file: string | undefined): unknown {
  return file ? JSON.parse(readFileSync(join(mocksDir, file), "utf8")) : undefined;
}

/** The GET endpoint whose data an endpoint works on: itself, or the list/view its path extends. */
function source(ep: EndpointMeta): EndpointMeta | undefined {
  if (ep.mock) return ep;
  const base = ep.path.replace(/\/actions\/[^/]+$/, "").replace(/\/\{id\}$/, "");
  return endpoints.filter((e) => e.mock && e.method === "GET" && (e.path === base || base.startsWith(e.path))).sort((a, b) => b.path.length - a.path.length)[0];
}

/** Example values for the path parameters, taken from the mock data. */
function exampleParams(ep: EndpointMeta): Record<string, string> {
  const out: Record<string, string> = {};
  const src = source(ep);
  let data = readMock(src?.mock);
  const scope = src?.pathParams?.[0];
  if (scope && scope !== "id" && isObj(data)) {
    const first = Object.keys(data)[0] ?? "example";
    out[scope] = first;
    data = data[first];
  }
  const firstId = isObj(data) && Array.isArray(data.items) && isObj(data.items[0]) ? data.items[0].id : undefined;
  for (const p of ep.pathParams ?? []) out[p] ??= p === "id" && typeof firstId === "string" ? firstId : `example-${p}`;
  return out;
}

/** The response this endpoint gives for the example parameters (what the mock server returns). */
function exampleResponse(ep: EndpointMeta, params: Record<string, string>): unknown {
  if (ep.kind === "action") return { ok: true, message: `${ep.summary.replace(/^"([^"]+)".*$/, "$1")}: done` };
  const src = source(ep);
  let data = readMock(src?.mock);
  const scope = src?.pathParams?.[0];
  if (scope && scope !== "id" && isObj(data)) data = data[params[scope] ?? ""];
  if (ep.kind === "update") {
    if (ep.pathParams?.includes("id") && isObj(data) && Array.isArray(data.items)) return data.items.find((r) => isObj(r) && r.id === params.id) ?? data.items[0];
    if (isObj(data)) return data.settings;
  }
  return data;
}

/** A realistic PATCH body: flip the first switch, or resend the first text field. */
function examplePatch(current: unknown): Json {
  if (!isObj(current)) return {};
  const entries = Object.entries(current).filter(([k]) => k !== "id" && k !== "to");
  const bool = entries.find(([, v]) => typeof v === "boolean");
  if (bool) return { [bool[0]]: !bool[1] };
  const other = entries.find(([, v]) => typeof v === "string" || typeof v === "number");
  return other ? { [other[0]]: other[1] } : {};
}

/** Shortens long lists in an example; returns how many items were dropped from `items`. */
function trimmed(v: unknown, key = ""): unknown {
  if (Array.isArray(v)) return v.slice(0, key === "items" ? 3 : 6).map((x) => trimmed(x));
  if (isObj(v)) return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, trimmed(x, k)]));
  return v;
}

// ---------------------------------------------------------------- markdown helpers

const code = (s: string) => `\`${s.replace(/\|/g, "\\|")}\``;
const sharedLink = (name: string) => `README.md#${name.toLowerCase()}`;

/** A type expression for a table cell; shared types link to their README section. */
function typeCell(expr: string): string {
  const base = expr.replace(/\[\]$/, "");
  const d = decls.get(base);
  if (d?.common && d.fields) return `[${code(expr)}](${sharedLink(base)})`;
  return code(expr);
}

function exampleCell(v: unknown): string {
  if (v === undefined) return "";
  if (Array.isArray(v)) return `${String(v.length)} item${v.length === 1 ? "" : "s"}`;
  if (isObj(v)) return "";
  const s = JSON.stringify(v);
  return code(s.length > 48 ? `${s.slice(0, 45)}…"` : s);
}

/** Describes fields that have no doc comment, from naming conventions the console uses. */
function autoDoc(name: string): string {
  if (name === "items") return "The rows, in display order.";
  if (name === "id") return "Stable id. Used in the path of row updates and row actions.";
  if (name === "to") return "Console route the row opens (detail page).";
  if (name === "settings") return "Values the admin can change on this page; PATCH them via the settings endpoint.";
  if (name === "stats") return "Headline figures at the top of the page.";
  if (name.endsWith("Note")) return `Secondary line shown under \`${name.slice(0, -4)}\`.`;
  if (name.endsWith("Trend")) return "Trend arrow.";
  if (name.endsWith("Tags")) return "Tags shown as chips.";
  if (name.endsWith("Pct")) return "Percentage, 0-100, drawn as a bar.";
  if (name === "status" || name.endsWith("Status")) return "Status label, shown as a coloured chip.";
  return "";
}

interface Row { path: string; type: string; required: boolean; doc: string; example: unknown }

/** Flattens a type into table rows (nested section types expanded, shared types linked). */
function rows(expr: string, example: unknown, prefix = "", subst: Record<string, string> = {}, depth = 0): Row[] {
  const e = (subst[expr.trim()] ?? expr).trim();
  const g = /^(\w+)<(.+)>$/.exec(e);
  let name = e;
  let partial = false;
  if (g?.[1] && g[2]) {
    if (g[1] === "Partial") { name = g[2]; partial = true; }
    else if (g[1] === "Record") return [];
    else { name = g[1]; const d0 = decls.get(name); if (d0?.params[0]) subst = { ...subst, [d0.params[0]]: g[2] }; }
  }
  const d = decls.get(name);
  if (!d?.fields || depth > 3) return [];
  const out: Row[] = [];
  for (const f of d.fields) {
    const t = f.type.replace(/\b[A-Z]\b/g, (p) => subst[p] ?? p);
    const value = isObj(example) ? example[f.name] : undefined;
    const path = `${prefix}${f.name}`;
    out.push({ path, type: t, required: !partial && !f.optional, doc: f.doc || autoDoc(f.name), example: value });
    const inner = t.replace(/\[\]$/, "");
    const innerDecl = decls.get(inner);
    if (innerDecl?.fields && !innerDecl.common) {
      const isArr = t.endsWith("[]");
      out.push(...rows(inner, isArr ? (Array.isArray(value) ? value[0] : undefined) : value, `${path}${isArr ? "[]" : ""}.`, {}, depth + 1));
    }
  }
  return out;
}

function table(r: Row[], withRequired = true): string {
  if (!r.length) return "";
  const head = withRequired ? "| Field | Type | Required | Example | Description |\n|---|---|---|---|---|" : "| Field | Type | Example | Description |\n|---|---|---|---|";
  return [head, ...r.map((x) => `| ${code(x.path)} | ${typeCell(x.type)} |${withRequired ? ` ${x.required ? "yes" : "no"} |` : ""} ${exampleCell(x.example)} | ${x.doc} |`)].join("\n");
}

const PARAM_DOC: Record<string, string> = {
  userId: "User id (`items[].id` of `GET /admin/v1/access/users`).",
  vendorId: "Vendor or partner organisation id (`GET /admin/v1/access/external`).",
  assistantId: "Assistant id (`items[].id` of `GET /admin/v1/assistants`).",
  collectionId: "Knowledge collection id (`GET /admin/v1/knowledge/collections`).",
  agentId: "Agent id (`GET /admin/v1/agents/agents`).",
  workflowId: "Workflow id (`GET /admin/v1/workflows/workflows`).",
  runId: "Run id, as shown in the runs list.",
  id: "Id of the row (`items[].id` in the list this row comes from).",
};

/** Error responses that apply to an endpoint. Codes are listed in README.md#errors. */
function errorsFor(ep: EndpointMeta): [number, string, string][] {
  const out: [number, string, string][] = [
    [401, "unauthenticated", "No session cookie, or the session expired."],
    [403, "forbidden", "The admin's role does not include this permission."],
  ];
  if (ep.pathParams?.length) out.push([404, "not_found", `No record for ${ep.pathParams.map((p) => `\`${p}\``).join(" / ")}, or it is outside the admin's scope.`]);
  if (ep.kind === "update") {
    out.push([400, "validation_failed", "A field is unknown, has the wrong type, or a value is not allowed."]);
    out.push([412, "precondition_failed", "`If-Match` does not match the current ETag (someone else changed it)."]);
    out.push([409, "change_request_required", "The field is a policy value: it changes only through an approved four-eyes ChangeRequest (I-9)."]);
  }
  if (ep.kind === "action") out.push([409, "conflict", "The action cannot run in the object's current state (already done, in progress, awaiting approval)."]);
  if (ep.method !== "GET") out.push([422, "idempotency_key_reused", "The same `Idempotency-Key` was sent earlier with a different body."]);
  out.push([500, "internal", "Unexpected server error. The response carries a trace id, never content (I-1)."]);
  return out.sort((a, b) => a[0] - b[0]);
}

const sectionOf = (ep: EndpointMeta) => ep.id.split(".")[0] ?? "";
const anchor = (ep: EndpointMeta) => ep.id.replace(/\./g, "").toLowerCase();
const fill = (path: string, params: Record<string, string>) => path.replace(/\{(\w+)\}/g, (_, n: string) => encodeURIComponent(params[n] ?? n));

// ---------------------------------------------------------------- one endpoint

function renderEndpoint(ep: EndpointMeta): string {
  const params = exampleParams(ep);
  const before = exampleResponse(ep, params);
  const body = ep.kind === "update" ? examplePatch(before) : undefined;
  // An update returns the object after the change.
  const response = body && isObj(before) ? { ...before, ...body } : before;
  const url = fill(ep.path, params);
  const out: string[] = [];

  out.push(`<a id="${anchor(ep)}"></a>`, "", `### ${ep.method} ${code(ep.path)}`, "", ep.summary, "");
  out.push(`Id ${code(ep.id)} · kind **${ep.kind}** · used by ${ep.usedBy.map((r) => code(r)).join(", ") || "—"}${ep.mock ? ` · mock ${code(`src/mocks/${ep.mock}`)}` : ""}`, "");

  // ---- request
  out.push("#### Request", "");
  const headers = ["Cookie: __Host-utinix_session=<session>", "Accept: application/json"];
  if (ep.method !== "GET") headers.push("Idempotency-Key: 6f1d0c3e-8a4b-4c55-9d1e-2b7f0a9c4e11");
  if (ep.kind === "update") headers.push('If-Match: "<etag from the last GET>"');
  if (body) headers.push("Content-Type: application/json");
  out.push("```http", `${ep.method} ${url} HTTP/1.1`, ...headers, ...(body ? ["", JSON.stringify(body, null, 2)] : []), "```", "");

  if (ep.pathParams?.length) {
    out.push("Path parameters:", "", "| Name | Type | Example | Description |", "|---|---|---|---|");
    for (const p of ep.pathParams) out.push(`| ${code(p)} | string | ${code(params[p] ?? "")} | ${PARAM_DOC[p] ?? ""} |`);
    out.push("");
  }
  if (ep.query?.length) out.push(`Query parameters: ${ep.query.map((q) => code(q)).join(", ")} (all optional).`, "");

  if (ep.kind === "update" && ep.request) {
    out.push(`Body: ${code(ep.request)}, JSON. Send only the fields that change; every field is optional.`, "");
    out.push(table(rows(ep.request, response).filter((x) => x.path !== "id" && x.path !== "to")), "");
  } else if (ep.kind === "action") {
    out.push("Body: none. The path names the action and its target; the console sends an empty POST.", "");
    out.push("> If this action needs input when it is built (a form, a reason, a file), declare a request type for it in `src/api/types` and on the endpoint, then run `pnpm docs:api`.", "");
  } else {
    out.push("Body: none.", "");
  }

  // ---- response
  out.push("#### Response", "");
  const status = "200 OK";
  out.push(`${status} · \`application/json\` · ${code(ep.response)}${ep.kind === "update" ? " (the whole object after the change)" : ""}`, "");
  const r = rows(ep.response, response);
  if (r.length) out.push(table(r), "");
  if (response !== undefined) {
    const items = isObj(response) && Array.isArray(response.items) ? response.items.length : 0;
    out.push(`Example${ep.pathParams?.length ? ` for ${Object.entries(params).map(([k, v]) => `\`${k}=${v}\``).join(", ")}` : ""}${items > 3 ? ` (first 3 of ${String(items)} items)` : ""}:`, "");
    out.push("```json", JSON.stringify(trimmed(response), null, 2), "```", "");
  }

  out.push("Errors (`application/problem+json`, see [README](README.md#errors)):", "", "| Status | Code | When |", "|---|---|---|");
  for (const [s, c, w] of errorsFor(ep)) out.push(`| ${String(s)} | ${code(c)} | ${w} |`);

  const types = [...new Set([ep.request ?? "", ep.response].flatMap((x) => x.match(/\b[A-Z]\w*\b/g) ?? []))]
    .map((n) => decls.get(n)).filter((d): d is Decl => !!d && !d.common);
  if (types.length) {
    const seen = new Set<string>();
    const walk = (d: Decl): Decl[] => {
      if (seen.has(d.name)) return [];
      seen.add(d.name);
      const nested = (d.fields ?? []).map((f) => decls.get(f.type.replace(/\[\]$/, ""))).filter((x): x is Decl => !!x && !x.common);
      return [d, ...nested.flatMap(walk)];
    };
    out.push("", "<details><summary>TypeScript</summary>", "", "```ts", types.flatMap(walk).map((d) => d.source).join("\n\n"), "```", "", "</details>");
  }
  return out.join("\n");
}

// ---------------------------------------------------------------- OpenAPI operation

function operation(ep: EndpointMeta): Json {
  const params = exampleParams(ep);
  const before = exampleResponse(ep, params);
  const patch = ep.kind === "update" ? examplePatch(before) : undefined;
  const response = patch && isObj(before) ? { ...before, ...patch } : before;
  const errs = errorsFor(ep);
  return {
    operationId: ep.id.replace(".", "_"),
    summary: ep.summary,
    tags: [ep.layer, sectionOf(ep)],
    parameters: [
      ...(ep.pathParams ?? []).map((p) => ({ name: p, in: "path", required: true, schema: { type: "string" }, example: params[p], description: PARAM_DOC[p]?.replace(/`/g, "") })),
      ...(ep.query ?? []).map((q) => ({ name: q, in: "query", required: false, schema: { type: "string" } })),
      ...(ep.method !== "GET" ? [{ $ref: "#/components/parameters/IdempotencyKey" }] : []),
      ...(ep.kind === "update" ? [{ $ref: "#/components/parameters/IfMatch" }] : []),
    ],
    ...(ep.kind === "update" && ep.request
      ? { requestBody: { required: true, content: { "application/json": { schema: schema(ep.request), example: patch } } } }
      : {}),
    responses: {
      "200": { description: ep.kind === "update" ? "The object after the change" : "OK", content: { "application/json": { schema: schema(ep.response), ...(response !== undefined ? { example: trimmed(response) } : {}) } } },
      ...Object.fromEntries(errs.map(([s, c, w]) => [String(s), { description: `${c}: ${w}`, content: { "application/problem+json": { schema: ref("Problem") } } }])),
    },
    "x-layer": ep.layer,
    "x-kind": ep.kind,
    "x-used-by": ep.usedBy,
    ...(ep.mock ? { "x-mock": `src/mocks/${ep.mock}` } : {}),
  };
}

// ---------------------------------------------------------------- write

mkdirSync(outDir, { recursive: true });
const byLayer = new Map<Layer, EndpointMeta[]>();
for (const ep of endpoints) byLayer.set(ep.layer, [...(byLayer.get(ep.layer) ?? []), ep]);
const layers = [...byLayer.keys()].sort();
const GENERATED = "<!-- Generated by `pnpm docs:api` from web/admin/src/api and src/mocks. Do not edit by hand. -->";

for (const layer of layers) {
  const list = byLayer.get(layer) ?? [];
  const sections = [...new Set(list.map(sectionOf))];
  const toc = sections.flatMap((s) => [
    `**${s}**`, "",
    "| Method | Path | Kind | Summary |", "|---|---|---|---|",
    ...list.filter((e) => sectionOf(e) === s).map((e) => `| ${e.method} | [${code(e.path)}](#${anchor(e)}) | ${e.kind} | ${e.summary.replace(/\|/g, "\\|")} |`),
    "",
  ]);
  const body = sections.map((s) => `## Section: ${s}\n\n${list.filter((e) => sectionOf(e) === s).map(renderEndpoint).join("\n\n---\n\n")}`);
  writeFileSync(join(outDir, `${layer}.md`), [
    `# ${LAYERS[layer]}`, "", GENERATED, "",
    `${String(list.length)} endpoints. Every request carries the session cookie; conventions, error codes and shared types are in [README.md](README.md).`, "",
    ...toc, ...body, "",
  ].join("\n"));
}

// shared types, as tables
const sharedTypes = [...decls.values()].filter((d) => d.common).map((d) => {
  const lines = [`### ${d.name}`, "", d.doc, ""];
  if (d.fields) {
    lines.push("| Field | Type | Required | Description |", "|---|---|---|---|");
    for (const f of d.fields) lines.push(`| ${code(f.name)} | ${typeCell(f.type)} | ${f.optional ? "no" : "yes"} | ${f.doc} |`);
  } else lines.push("```ts", d.source.trim(), "```");
  return lines.join("\n");
});

const kinds = endpoints.reduce<Record<string, number>>((m, e) => ({ ...m, [e.kind]: (m[e.kind] ?? 0) + 1 }), {});
writeFileSync(join(outDir, "README.md"), [
  "# Admin API reference", "", GENERATED, "",
  `Every call the admin console makes: ${String(endpoints.length)} endpoints under \`/admin/v1\` (${Object.entries(kinds).map(([k, n]) => `${String(n)} ${k}`).join(", ")}).`,
  "Each layer file gives, per endpoint, the full request (method, URL, headers, path parameters, body with every field) and the full response (every field with an example value, an example body, error responses).",
  "[`openapi.json`](openapi.json) holds the same as an OpenAPI 3.1 draft: load it in Swagger UI or Prism, or generate a FastAPI stub from it.", "",
  "| Layer | Endpoints | list | get | update | action |", "|---|---|---|---|---|---|",
  ...layers.map((l) => {
    const list = byLayer.get(l) ?? [];
    const n = (k: string) => String(list.filter((e) => e.kind === k).length);
    return `| [${LAYERS[l]}](${l}.md) | ${String(list.length)} | ${n("list")} | ${n("get")} | ${n("update")} | ${n("action")} |`;
  }),
  "",
  "## Conventions", "",
  "From `contracts/openapi/admin.yaml` (plan section 4.8):", "",
  "- **Identity**: the `__Host-utinix_session` cookie (HttpOnly, Secure, SameSite=Strict) only. No request carries a user id, email or token; the backend takes the admin from the session (I-2, I-3).",
  "- **Reads** are `GET` with no body. `list` endpoints return `{ items, total }`; cursor pagination (`cursor`, `limit`, response `nextCursor`) is added when the backend implements it. Until then the console searches and pages on the client.",
  "- **Updates** are `PATCH` with only the changed fields and return the whole object after the change. They carry `If-Match` with the ETag from the last `GET` (the console will send it once the backend returns ETags). Policy values change only through an approved ChangeRequest (I-9).",
  "- **Actions** are `POST …/actions/<name>` (or `…/{id}/actions/<name>` for one row) and return `ActionResult`; its `message` is shown to the admin. Write actions that touch other systems run only after an approved ActionRequest (I-8).",
  "- Every `PATCH` and `POST` carries an `Idempotency-Key` (a UUID per user action). A retry with the same key returns the first result.",
  "- Request and response bodies are `application/json`, UTF-8. Errors are `application/problem+json`.",
  "- Masked values (Aadhaar, phone, consumer numbers) arrive masked; there is no unmask endpoint (I-6).", "",
  "## Errors", "",
  "Every error is RFC 9457 problem details with a stable `code` the console can switch on:", "",
  "```json",
  JSON.stringify({ type: "about:blank", title: "Not found", status: 404, code: "not_found", detail: "No assistant with this id." }, null, 2),
  "```", "",
  "| Status | Code | Applies to | When |", "|---|---|---|---|",
  "| 400 | `validation_failed` | update | A field is unknown, has the wrong type, or a value is not allowed. |",
  "| 401 | `unauthenticated` | all | No session cookie, or the session expired. The console sends the admin to sign in. |",
  "| 403 | `forbidden` | all | The admin's role does not include this permission. |",
  "| 404 | `not_found` | endpoints with path parameters | No record with that id, or it is outside the admin's scope. |",
  "| 409 | `conflict` | action | The action cannot run in the object's current state. |",
  "| 409 | `change_request_required` | update | A policy value: it changes only through an approved four-eyes ChangeRequest. |",
  "| 412 | `precondition_failed` | update | `If-Match` is stale: someone else changed the object. |",
  "| 422 | `idempotency_key_reused` | update, action | The same `Idempotency-Key` came with a different body. |",
  "| 500 | `internal` | all | Unexpected error. Carries a trace id, never user content (I-1). |", "",
  "These codes are a proposal from the console; add them to `contracts/openapi/admin.yaml` as each layer builds its endpoints.", "",
  "## How the console calls these", "",
  "- Declarations: `src/api/endpoints/<section>.ts` (`defineEndpoint`); types: `src/api/types/<section>.ts`.",
  "- Pages read with `useApiQuery` and write with `useApiMutation`, `ActionButton` and the `Setting*` controls.",
  "- In development Mock Service Worker (`src/mock-server`) answers every endpoint from `src/mocks/<section>/*.json`; the examples here are those files. `VITE_API_MOCKS=false` sends requests to the real backend.",
  "- To change an endpoint: edit its declaration and type, update its mock, run `pnpm docs:api`.", "",
  "## Shared types", "", ...sharedTypes.flatMap((s) => [s, ""]),
  "## All endpoints", "",
  "| Method | Path | Layer | Kind |", "|---|---|---|---|",
  ...[...endpoints].sort((a, b) => a.path.localeCompare(b.path) || a.method.localeCompare(b.method)).map((e) => `| ${e.method} | [${code(e.path)}](${e.layer}.md#${anchor(e)}) | ${e.layer} | ${e.kind} |`),
  "",
].join("\n"));

// OpenAPI draft
const paths: Record<string, Json> = {};
for (const ep of endpoints) {
  const item = paths[ep.path] ?? {};
  item[ep.method.toLowerCase()] = operation(ep);
  paths[ep.path] = item;
}
const openapi = {
  openapi: "3.1.0",
  info: {
    title: "Utinix AI - admin API (console draft)",
    version: "0.0.0-draft",
    description: "Generated by `pnpm docs:api` from web/admin/src/api. Draft of every endpoint the admin console calls; contracts/openapi/admin.yaml stays the source of truth as endpoints are built.",
  },
  servers: [{ url: "/" }],
  security: [{ session: [] }],
  tags: layers.map((l) => ({ name: l, description: LAYERS[l] })),
  paths,
  components: {
    securitySchemes: { session: { type: "apiKey", in: "cookie", name: "__Host-utinix_session", description: "HttpOnly, Secure, SameSite=Strict BFF session cookie (invariant I-3)" } },
    parameters: {
      IdempotencyKey: { name: "Idempotency-Key", in: "header", required: true, schema: { type: "string", format: "uuid" }, description: "One UUID per user action; a retry with the same key returns the first result." },
      IfMatch: { name: "If-Match", in: "header", required: false, schema: { type: "string" }, description: "ETag from the last GET of this object." },
    },
    schemas: {
      ...Object.fromEntries(Object.entries(components).sort(([a], [b]) => a.localeCompare(b))),
      Problem: {
        type: "object", description: "RFC 9457 problem details with a stable machine-readable code", required: ["type", "title", "status", "code"],
        properties: { type: { type: "string" }, title: { type: "string" }, status: { type: "integer" }, detail: { type: "string" }, code: { type: "string" } },
      },
    },
  },
};
writeFileSync(join(outDir, "openapi.json"), `${JSON.stringify(openapi, null, 2)}\n`);

// check: every $ref resolves
const text = JSON.stringify(openapi);
const missing = [...new Set([...text.matchAll(/"#\/components\/(schemas|parameters)\/(\w+)"/g)].filter((m) => !(openapi.components as Record<string, Json>)[m[1] ?? ""]?.[m[2] ?? ""]).map((m) => m[2]))];
if (unknownTypes.size || missing.length) process.stderr.write(`Unresolved types: ${[...unknownTypes, ...missing].join(", ")}\n`);
process.stdout.write(`Wrote ${String(layers.length + 2)} files to docs/api for ${String(endpoints.length)} endpoints (${String(Object.keys(components).length)} schemas).\n`);
