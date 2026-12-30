import { http, HttpResponse } from "msw";
import { apiBase } from "config";
import {
  ME_ID,
  SAMPLE_FILES,
  ingest,
  knowledgeById,
  mockKnowledge,
  settleDoc,
  stripInternal,
  toKnowledgeItem,
  type MockKnowledge,
  type MockKnowledgeDoc,
} from "data/knowledge";
import { userById } from "data/users";

const api = (p: string): string => `${apiBase}${p}`;
const notFound = (): Response => new HttpResponse(null, { status: 404 });
const forbidden = (): Response => new HttpResponse(null, { status: 403 });

const guard = (id: unknown): MockKnowledge | Response => {
  const k = knowledgeById(String(id));
  if (!k) return notFound();
  if (k.noAccess) return forbidden();
  return k;
};

const isErr = (v: MockKnowledge | Response): v is Response => v instanceof Response;

export const knowledgeHandlers = [
  // GET /knowledge (list root) is served by resources.ts.
  http.get(api("/knowledge/:id"), ({ params }) => {
    const k = knowledgeById(String(params.id));
    if (!k) return notFound();
    // Restricted collections still return a header so the UI can show "request access".
    return HttpResponse.json(toKnowledgeItem(k, true));
  }),
  http.patch(api("/knowledge/:id"), async ({ params, request }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    const patch = (await request.json()) as { name?: string; dept?: string };
    if (patch.name !== undefined && patch.name.trim() !== "") k.name = patch.name.trim();
    if (patch.dept !== undefined) k.dept = patch.dept;
    return HttpResponse.json(toKnowledgeItem(k, true));
  }),
  http.post(api("/knowledge"), async ({ request }) => {
    const body = (await request.json()) as { name: string; dept: string; sensitivity?: "internal" | "restricted" };
    const k: MockKnowledge = {
      id: `k_${Math.random().toString(36).slice(2, 7)}`,
      name: body.name.trim(),
      dept: body.dept,
      ownerId: ME_ID,
      editorIds: [],
      sensitivity: body.sensitivity ?? "internal",
      noAccess: false,
      count: 0,
      quality: [100, 100],
      sources: [{ icon: "material-symbols:upload-rounded", name: "Uploads", path: "Added by people", schedule: "As added" }],
      usedBy: [],
      docs: [],
      review: [],
      mySuggestions: [],
    };
    mockKnowledge.unshift(k);
    return HttpResponse.json(toKnowledgeItem(k, true), { status: 201 });
  }),
  http.delete(api("/knowledge/:id"), ({ params }) => {
    const i = mockKnowledge.findIndex((k) => k.id === params.id);
    if (i < 0) return notFound();
    mockKnowledge.splice(i, 1);
    return new HttpResponse(null, { status: 204 });
  }),
  http.get(api("/knowledge/:id/docs"), ({ params }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    return HttpResponse.json({ items: k.docs.map((d) => stripInternal(settleDoc(k, d))) });
  }),
  http.post(api("/knowledge/:id/docs"), async ({ params, request }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    if (request.headers.get("content-type")?.startsWith("multipart/form-data") === true) {
      const file = (await request.formData()).get("file");
      const [doc] = file instanceof File ? ingest(k, [file.name]) : [];
      return doc === undefined ? new HttpResponse(null, { status: 400 }) : HttpResponse.json(stripInternal(doc), { status: 202 });
    }
    const body = (await request.json()) as { names?: string[]; sample?: boolean; replaces?: string };
    if (body.replaces !== undefined) {
      const old = k.docs.find((d) => d.id === body.replaces);
      if (old) old.status = "superseded";
    }
    let created: MockKnowledgeDoc[];
    if (body.sample === true) {
      created = SAMPLE_FILES.flatMap((s) => ingest(k, [s.name], s.opts));
    } else {
      created = ingest(k, body.names ?? []);
    }
    return HttpResponse.json({ items: created.map(stripInternal) }, { status: 202 });
  }),
  http.patch(api("/knowledge/:id/docs/:docId"), async ({ params, request }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    const d = k.docs.find((x) => x.id === params.docId);
    if (!d) return notFound();
    const patch = (await request.json()) as { status?: "superseded" | "live" };
    if (patch.status !== undefined) {
      if (patch.status === "live" && d.status === "held") {
        d.note = "Personal data masked";
        d.reason = "Personal data masked";
        k.count += 1;
      }
      d.status = patch.status;
    }
    return HttpResponse.json(stripInternal(d));
  }),
  http.delete(api("/knowledge/:id/docs/:docId"), ({ params }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    const d = k.docs.find((x) => x.id === params.docId);
    if (d?.status === "live") k.count = Math.max(0, k.count - 1);
    k.docs = k.docs.filter((x) => x.id !== params.docId);
    return new HttpResponse(null, { status: 204 });
  }),
  http.post(api("/knowledge/:id/suggestions"), async ({ params, request }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    const body = (await request.json()) as { name: string; reason: string };
    const me = userById(ME_ID);
    const d: MockKnowledgeDoc = {
      id: `kr_${Date.now().toString(36)}`,
      name: body.name === "" ? "Suggested document.pdf" : body.name,
      type: "PDF",
      ...(me && { by: me }),
      effectiveAt: "Today",
      status: "review",
      quality: 98,
      pages: 4,
      note: `Suggested by ${me?.name ?? "you"}${body.reason.trim() === "" ? "" : ` - ${body.reason.trim()}`}`,
      reason: body.reason,
    };
    k.review.unshift(d);
    k.mySuggestions = [...k.mySuggestions, d.name];
    return HttpResponse.json(stripInternal(d), { status: 201 });
  }),
  http.get(api("/knowledge/:id/review"), ({ params }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    return HttpResponse.json({ items: k.review.map(stripInternal) });
  }),
  http.post(api("/knowledge/:id/review/:docId/approve"), ({ params }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    const i = k.review.findIndex((d) => d.id === params.docId);
    const d = k.review[i];
    if (i < 0 || !d) return notFound();
    k.review.splice(i, 1);
    d.status = "live";
    d.note = "Approved by you";
    k.docs.unshift(d);
    k.count += 1;
    return HttpResponse.json({ ok: true, status: "live" });
  }),
  http.post(api("/knowledge/:id/review/:docId/reject"), async ({ params, request }) => {
    const k = guard(params.id);
    if (isErr(k)) return k;
    const i = k.review.findIndex((d) => d.id === params.docId);
    if (i < 0) return notFound();
    k.review.splice(i, 1);
    const reason = (await request.json()) as { comment?: string };
    return HttpResponse.json({ ok: true, status: "rejected", reason });
  }),
  http.post(api("/knowledge/:id/access-requests"), () =>
    HttpResponse.json({ ok: true }, { status: 202 }),
  ),
  http.get(api("/knowledge/:id/search"), ({ request }) => {
    const q = new URL(request.url).searchParams.get("q") ?? "";
    return HttpResponse.json({
      hits: [
        { snippet: `"${q}" - a matching clause at p. 12`, docId: "kd_t1", page: 12, score: 0.91 },
        { snippet: `Related mention of "${q}" at p. 34`, docId: "kd_t1", page: 34, score: 0.78 },
      ],
    });
  }),
];
