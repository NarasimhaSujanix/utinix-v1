import { delay, http, HttpResponse } from "msw";
import { apiBase } from "config";
import { knowledgeById } from "data/knowledge";
import {
  ME,
  assistantById,
  mockAssistants,
  newAssistantRecord,
  nextId,
  people,
  personById,
  toCard,
  type AsstRecord,
  type StoredDoc,
} from "data/assistants";
import type {
  AssistantDetail,
  AssistantDocDto,
  AssistantSetupPatch,
  AssistantTestDto,
  ReleaseGateDto,
} from "services/api/assistants";

const api = (p: string): string => `${apiBase}${p}`;
const THRESHOLD = 90;
const notFound = (): Response => new HttpResponse(null, { status: 404 });

const STAGES = ["uploading", "reading", "checkingPii", "indexing"] as const;
const STAGE_MS = 1100;

const docStage = (d: StoredDoc): AssistantDocDto => {
  const { startedAt, held, ...rest } = d;
  if (startedAt === undefined) return rest;
  const idx = Math.floor((Date.now() - startedAt) / STAGE_MS);
  const stage = STAGES[idx];
  if (stage !== undefined) return { ...rest, stage };
  if (held === true) return { ...rest, stage: "held", note: "12 phone numbers and 3 consumer names found" };
  return { ...rest, stage: "draft" };
};

const runResult = (a: AsstRecord, t: { needs?: string }): "pass" | "fail" => {
  if (t.needs === undefined) return "pass";
  const k = t.needs.toLowerCase();
  const inQa = a.qa.some((x) => `${x.q} ${x.a}`.toLowerCase().includes(k));
  const inDocs = a.docs.some((d) => d.name.toLowerCase().includes(k) && d.stage !== "superseded");
  return inQa || inDocs ? "pass" : "fail";
};

const passStats = (a: AsstRecord): { passPct: number; total: number; passed: number } => {
  const total = a.tests.length;
  const passed = a.tests.filter((t) => t.result === "pass").length;
  return { total, passed, passPct: total === 0 ? 0 : Math.round((passed / total) * 100) };
};

const gateOf = (a: AsstRecord): ReleaseGateDto => {
  const s = passStats(a);
  return {
    passPct: s.passPct,
    testsTotal: s.total,
    testsPassed: s.passed,
    leaks: a.leaks,
    permChecks: a.groups.length,
    threshold: THRESHOLD,
  };
};

const touch = (a: AsstRecord, change: string): void => {
  if (!a.draftChanges.includes(change)) a.draftChanges.push(change);
};

const detailOf = (a: AsstRecord): AssistantDetail => {
  const s = passStats(a);
  const owner = personById(a.ownerId);
  const lastUpdate = a.versions[0]?.at ?? "-";
  return {
    ...toCard(a),
    ver: a.ver,
    canEdit: a.ownerId === ME.id || a.editorIds.includes(ME.id),
    ownerName: owner.name,
    know: a.know,
    toolsText: a.toolsText,
    instructions: a.instructions,
    welcome: a.welcome,
    starters: a.starters,
    length: a.length,
    languages: a.languages,
    kpis: [
      { label: "Questions this month", value: a.stats.q.toLocaleString("en-IN") },
      { label: "Rated helpful", value: `${String(a.stats.help)}%` },
      { label: "Could not answer", value: String(a.gaps.length) },
      { label: "Test questions correct", value: s.total === 0 ? "-" : `${String(s.passPct)}%` },
    ],
    gaps: a.gaps,
    feedback: a.feedback,
    knowledgeSummary: `${String(a.collections.filter((c) => c.on).length)} collections searched, ${String(
      a.docs.filter((d) => d.stage !== "superseded").length,
    )} own documents, ${String(a.qa.length)} curated answers. Last updated ${lastUpdate}.`,
    recentChanges: a.versions.slice(0, 3).map((v) => ({ at: v.at, by: v.by, summary: `v${String(v.ver)} ${v.summary}` })),
    docs: a.docs.map(docStage),
    qa: a.qa,
    collections: a.collections,
    tools: a.tools,
    tests: a.tests.map((t): AssistantTestDto => ({ id: t.id, question: t.question, goodAnswer: t.goodAnswer, result: t.result })),
    passPct: s.passPct,
    threshold: THRESHOLD,
    owner,
    editors: a.editorIds.map(personById),
    candidates: people.filter((p) => p.id !== a.ownerId && !a.editorIds.includes(p.id)),
    groups: a.groups,
    versions: a.draftChanges.length
      ? [
          { ver: a.ver + 1, at: "Today", by: ME.name, summary: a.draftChanges.join("; "), status: "draft" },
          ...a.versions,
        ]
      : a.versions,
    draftChanges: a.draftChanges,
  };
};

export const assistantsHandlers = [
  // GET /assistants (list root) is served by resources.ts as { items }.
  http.get(api("/assistants/:id"), ({ params }) => {
    const a = assistantById(String(params.id));
    return a ? HttpResponse.json(detailOf(a)) : notFound();
  }),
  http.patch(api("/assistants/:id"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const p = (await request.json()) as AssistantSetupPatch;
    if (p.name !== undefined) a.name = p.name;
    if (p.desc !== undefined) a.desc = p.desc;
    if (p.instructions !== undefined) a.instructions = p.instructions;
    if (p.welcome !== undefined) a.welcome = p.welcome;
    if (p.starters !== undefined) a.starters = p.starters;
    if (p.length !== undefined) a.length = p.length;
    if (p.languages !== undefined) a.languages = p.languages;
    touch(a, "Edited setup");
    return HttpResponse.json(detailOf(a));
  }),
  http.post(api("/assistants"), async ({ request }) => {
    const body = (await request.json()) as {
      name: string;
      desc?: string;
      instructions?: string;
      publishScope?: "me" | "request";
    };
    const rec = newAssistantRecord(body.name, body.desc ?? "", body.instructions ?? "");
    if (body.publishScope === "request") rec.status = "pendingApproval";
    mockAssistants.unshift(rec);
    return HttpResponse.json(toCard(rec), { status: 201 });
  }),
  http.post(api("/assistants/:id/duplicate"), ({ params }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const copy: AsstRecord = {
      ...structuredClone(a),
      id: nextId("my"),
      name: `${a.name} (copy)`,
      status: "private",
      ownerId: ME.id,
      ownedByMe: true,
      madeByMe: true,
      uses: 0,
      ver: 1,
      groups: ["Only me"],
      editorIds: [],
      draftChanges: [],
      versions: [{ ver: 1, at: "Today", by: ME.name, summary: `Duplicated from ${a.name}`, status: "live" }],
    };
    mockAssistants.unshift(copy);
    return HttpResponse.json(toCard(copy), { status: 201 });
  }),
  http.post(api("/assistants/:id/request-publish"), ({ params }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    a.status = "pendingApproval";
    return HttpResponse.json({ ok: true });
  }),
  http.post(api("/assistants/:id/request-access"), () => HttpResponse.json({ ok: true })),

  // Tests
  http.post(api("/assistants/:id/tests"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const b = (await request.json()) as { question: string; goodAnswer: string };
    a.tests.push({ id: nextId("t"), question: b.question, goodAnswer: b.goodAnswer, result: null });
    touch(a, "Added a test question");
    return HttpResponse.json({ ok: true }, { status: 201 });
  }),
  http.delete(api("/assistants/:id/tests/:tid"), ({ params }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    a.tests = a.tests.filter((t) => t.id !== params.tid);
    return new HttpResponse(null, { status: 204 });
  }),
  http.post(api("/assistants/:id/tests/run"), async ({ params }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    await delay(900);
    a.tests = a.tests.map((t) => ({ ...t, result: runResult(a, t) }));
    return HttpResponse.json(gateOf(a));
  }),

  // Curated answers
  http.post(api("/assistants/:id/qa"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const b = (await request.json()) as { q: string; a: string };
    a.qa.push({ id: nextId("q"), q: b.q, a: b.a });
    a.gaps = a.gaps.filter((g) => g.question !== b.q);
    touch(a, "Added a curated answer");
    return HttpResponse.json({ ok: true }, { status: 201 });
  }),
  http.post(api("/assistants/:id/collections"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    // Only the owner may give an assistant more knowledge.
    if (a.ownerId !== ME.id) return new HttpResponse(null, { status: 403 });
    const b = (await request.json()) as { collectionId: string };
    const k = knowledgeById(b.collectionId);
    if (!k) return notFound();
    // The seed data gives assistants their own collection ids, so match the name as well.
    const existing = a.collections.find((x) => x.id === k.id || x.name === k.name);
    if (existing) existing.on = true;
    else a.collections.push({ id: k.id, name: k.name, on: true });
    touch(a, `Searched ${k.name}`);
    return new HttpResponse(null, { status: 204 });
  }),
  http.patch(api("/assistants/:id/collections/:cid"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const b = (await request.json()) as { on: boolean };
    const c = a.collections.find((x) => x.id === params.cid);
    if (!c) return notFound();
    c.on = b.on;
    touch(a, `${b.on ? "Searched" : "Stopped searching"} ${c.name}`);
    return HttpResponse.json({ ok: true });
  }),

  // Documents
  http.post(api("/assistants/:id/docs"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const b = (await request.json()) as { name: string; size?: number };
    const size = b.size ?? 0;
    const held = /aadhaar|pii|personal|consumer-list/i.test(b.name);
    const d: StoredDoc = {
      id: nextId("d"),
      name: b.name,
      size: size > 1048576 ? `${(size / 1048576).toFixed(1)} MB` : `${String(Math.max(1, Math.round(size / 1024)))} KB`,
      pages: 2 + ((b.name.length * 7) % 60),
      by: ME.name,
      effective: "Today",
      stage: "uploading",
      startedAt: Date.now(),
      held,
    };
    a.docs.unshift(d);
    touch(a, `Added document "${b.name}"`);
    return HttpResponse.json(docStage(d), { status: 201 });
  }),
  http.delete(api("/assistants/:id/docs/:did"), ({ params }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    a.docs = a.docs.filter((d) => d.id !== params.did);
    touch(a, "Removed a document");
    return new HttpResponse(null, { status: 204 });
  }),
  http.post(api("/assistants/:id/docs/:did/mask"), ({ params }) => {
    const a = assistantById(String(params.id));
    const d = a?.docs.find((x) => x.id === params.did);
    if (!a || !d) return notFound();
    d.held = false;
    d.startedAt = Date.now() - STAGE_MS * 3;
    delete d.note;
    return HttpResponse.json({ ok: true });
  }),

  // Tools
  http.patch(api("/assistants/:id/tools/:key"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    const t = a?.tools.find((x) => x.key === params.key);
    if (!a || !t) return notFound();
    const b = (await request.json()) as { on: boolean };
    t.on = b.on;
    touch(a, `${b.on ? "Turned on" : "Turned off"} ${t.tool}`);
    return HttpResponse.json({ ok: true });
  }),
  http.post(api("/assistants/:id/tools/:key/request"), () => HttpResponse.json({ ok: true })),

  // Access
  http.post(api("/assistants/:id/editors"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const b = (await request.json()) as { userId: string };
    if (!a.editorIds.includes(b.userId)) a.editorIds.push(b.userId);
    return HttpResponse.json({ ok: true });
  }),
  http.delete(api("/assistants/:id/editors/:uid"), ({ params }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    a.editorIds = a.editorIds.filter((x) => x !== params.uid);
    return new HttpResponse(null, { status: 204 });
  }),

  // Release
  http.post(api("/assistants/:id/release-check"), async ({ params }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    await delay(900);
    a.tests = a.tests.map((t) => ({ ...t, result: runResult(a, t) }));
    return HttpResponse.json(gateOf(a));
  }),
  http.post(api("/assistants/:id/publish"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const b = (await request.json()) as { comment?: string };
    const g = gateOf(a);
    if (g.passPct < THRESHOLD || g.leaks > 0) {
      return HttpResponse.json({ title: "Release gate not met" }, { status: 422 });
    }
    const pending = a.status === "private" || a.status === "pendingApproval";
    const summary = (b.comment ?? "").trim() || a.draftChanges.join("; ") || "Published";
    a.versions = a.versions.map((v) => (v.status === "live" ? { ...v, status: "superseded" as const } : v));
    a.ver += 1;
    a.versions.unshift({
      ver: a.ver,
      at: "Today",
      by: ME.name,
      summary,
      status: pending ? "pendingApproval" : "live",
    });
    a.docs = a.docs.map((d) => {
      const { startedAt, ...rest } = d;
      return startedAt !== undefined && Date.now() - startedAt > STAGE_MS * 4 && d.held !== true
        ? { ...rest, stage: "live" as const }
        : d;
    });
    a.draftChanges = [];
    if (pending) a.status = "pendingApproval";
    return HttpResponse.json({ liveVersion: a.ver, pendingApproval: pending });
  }),
  http.post(api("/assistants/:id/restore"), async ({ params, request }) => {
    const a = assistantById(String(params.id));
    if (!a) return notFound();
    const b = (await request.json()) as { ver: number };
    touch(a, `Restore version ${String(b.ver)}`);
    return HttpResponse.json({ ok: true });
  }),
  http.delete(api("/assistants/:id"), ({ params }) => {
    const i = mockAssistants.findIndex((x) => x.id === params.id);
    if (i >= 0) mockAssistants.splice(i, 1);
    return new HttpResponse(null, { status: 204 });
  }),
];
