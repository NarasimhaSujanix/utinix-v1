import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, setTransport } from "../client";
import { addFileToCollection, anyProcessing, createCollection, getCollection, getCollectionWizard, listCollections, uploadFile, type CollectionDoc } from "./collections";

const seen: Request[] = [];

/** Answers each request in turn with the next status and JSON body, and keeps the requests. */
function answer(...replies: [number, unknown][]) {
  let i = 0;
  setTransport((request) => {
    seen.push(request);
    const [status, body] = replies[i++] ?? [500, { code: "unexpected" }];
    return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }));
  });
}

const path = (r: Request | undefined) => (r ? new URL(r.url).pathname : "");

beforeEach(() => {
  seen.length = 0;
  vi.stubGlobal("window", { location: { origin: "http://console.test" } });
  vi.stubGlobal("document", { cookie: "__Host-utinix_csrf=csrf-test" });
});

afterEach(() => {
  vi.unstubAllGlobals();
  setTransport((request) => fetch(request));
});

describe("collections live client (AD-KN-01/02/03)", () => {
  it("lists collections with a plain GET: no body, no idempotency key", async () => {
    answer([200, { items: [], stats: [] }]);
    expect(await listCollections()).toEqual({ items: [], stats: [] });
    expect(seen[0]?.method).toBe("GET");
    expect(path(seen[0])).toBe("/admin/v1/collections");
    expect(seen[0]?.headers.get("Idempotency-Key")).toBeNull();
  });

  it("reads the wizard from /admin/v1/collections/wizard", async () => {
    answer([200, { groups: [], sensitivities: ["Public", "Internal", "Restricted"] }]);
    await getCollectionWizard();
    expect(path(seen[0])).toBe("/admin/v1/collections/wizard");
  });

  it("creates with only the fields the server acts on, the draft's key and the CSRF token", async () => {
    answer([201, { id: "c-1", name: "HR rules" }]);
    const row = await createCollection({ name: "HR rules", description: "Leave and transfers", groups: ["HR-CO"], sensitivity: "Internal" }, "draft-key");
    expect(row.id).toBe("c-1");
    const r = seen[0];
    expect(r?.method).toBe("POST");
    expect(path(r)).toBe("/admin/v1/collections");
    expect(r?.headers.get("Content-Type")).toBe("application/json");
    expect(r?.headers.get("Idempotency-Key")).toBe("draft-key");
    expect(r?.headers.get("X-CSRF-Token")).toBe("csrf-test");
    expect(await r?.json()).toEqual({ name: "HR rules", description: "Leave and transfers", groups: ["HR-CO"], sensitivity: "Internal" });
  });

  it("turns a 409 problem into an ApiError with the status and code", async () => {
    answer([409, { type: "about:blank", title: "Conflict", status: 409, code: "name_taken", detail: "A collection with this name exists." }]);
    const err = await createCollection({ name: "HR rules", description: "", groups: ["HR-CO"], sensitivity: "Internal" }, "k").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).status).toBe(409);
    expect((err as ApiError).code).toBe("name_taken");
  });

  it("puts the collection id in the path, encoded", async () => {
    answer([200, { id: "a/b", documents: [] }]);
    await getCollection("a/b");
    expect(seen[0]?.url).toBe("http://console.test/admin/v1/collections/a%2Fb");
  });
});

describe("uploads (AD-KN-17)", () => {
  it("sends one multipart part named file, with its filename, and lets the browser set the boundary", async () => {
    answer([201, { object_ref: "obj-1", name: "Leave rules.pdf", media_type: "application/pdf", size_bytes: 5 }]);
    const stored = await uploadFile(new File(["%PDF-"], "Leave rules.pdf", { type: "application/pdf" }));
    expect(stored.object_ref).toBe("obj-1");
    const r = seen[0];
    expect(r?.method).toBe("POST");
    expect(path(r)).toBe("/admin/v1/uploads");
    expect(r?.headers.get("Content-Type")).toMatch(/^multipart\/form-data; boundary=/);
    expect(r?.headers.get("X-CSRF-Token")).toBe("csrf-test");
    const form = await r?.formData();
    expect([...(form?.keys() ?? [])]).toEqual(["file"]);
    const part = form?.get("file");
    expect(part).toBeInstanceOf(File);
    expect((part as File).name).toBe("Leave rules.pdf");
  });

  it("adds a file to a collection: store it, then queue it with the stored (masked) name", async () => {
    answer(
      [201, { object_ref: "obj-2", name: "Staff list XXXXXX.xlsx", media_type: "application/zip", size_bytes: 3 }],
      [202, { job_id: "job-1", state: "pending" }],
    );
    const job = await addFileToCollection("c-1", new File(["abc"], "Staff list 9876543210.xlsx"));
    expect(job).toEqual({ job_id: "job-1", state: "pending" });
    expect(seen.map(path)).toEqual(["/admin/v1/uploads", "/admin/v1/ingestions"]);
    expect(seen[1]?.headers.get("Idempotency-Key")).toBeTruthy();
    expect(await seen[1]?.json()).toEqual({ collection_id: "c-1", object_ref: "obj-2", filename: "Staff list XXXXXX.xlsx" });
  });

  it("passes the file's effective date to the ingestion when one is given", async () => {
    answer(
      [201, { object_ref: "obj-3", name: "Circular.pdf", media_type: "application/pdf", size_bytes: 3 }],
      [202, { job_id: "job-2", state: "pending" }],
    );
    await addFileToCollection("c-1", new File(["abc"], "Circular.pdf"), "2026-04-01");
    expect(await seen[1]?.json()).toEqual({ collection_id: "c-1", object_ref: "obj-3", filename: "Circular.pdf", effective_from: "2026-04-01" });
  });

  it("sends the wizard's stored settings in the create body", async () => {
    answer([201, { id: "c-2", name: "Tariff orders" }]);
    const body = {
      name: "Tariff orders", description: "", groups: ["Commercial-CO"], sensitivity: "Internal", department: "d-1", ownerId: null,
      fileTypes: ["PDF"], exclude: "*draft*", maxFileMb: 50, duplicates: "Keep one copy" as const, pii: "Hold for the owner's review",
      profile: "Knowledge", effectiveFrom: "I set it per file",
    };
    await createCollection(body, "draft-key-2");
    expect(await seen[0]?.json()).toEqual(body);
  });

  it("does not queue anything when the upload is refused", async () => {
    answer([415, { status: 415, code: "type_not_allowed", detail: "File type not accepted" }]);
    const err = await addFileToCollection("c-1", new File(["MZ"], "setup.exe")).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).message).toBe("File type not accepted");
    expect(seen).toHaveLength(1);
  });
});

describe("anyProcessing", () => {
  const doc = (status: string) => ({ status }) as CollectionDoc;
  it("is true while a document is still being read, so the page keeps polling", () => {
    expect(anyProcessing({ documents: [doc("Live"), doc("Processing")] })).toBe(true);
  });
  it("is false once every document has settled, so polling stops", () => {
    expect(anyProcessing({ documents: [doc("Live"), doc("Held"), doc("Quarantined"), doc("Failed")] })).toBe(false);
    expect(anyProcessing({ documents: [] })).toBe(false);
  });
});
