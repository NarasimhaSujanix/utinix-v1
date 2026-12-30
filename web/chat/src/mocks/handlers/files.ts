import { http, HttpResponse } from "msw";
import { apiBase } from "config";
import type { FileItem } from "services/api/files";

const api = (p: string): string => `${apiBase}${p}`;

const at = "2026-12-30T09:00:00Z";
const file = (id: string, name: string, size: number, over: Partial<FileItem>): FileItem => ({
  id,
  parentId: null,
  kind: "file",
  name,
  access: "owner",
  ownerIsMe: true,
  size,
  mime: "application/pdf",
  scan: "clean",
  reading: null,
  shared: false,
  createdAt: at,
  updatedAt: at,
  trashedAt: null,
  ...over,
});

// The top of the user's file space (Utinix Files): one file in each state the list shows.
const seed = (): FileItem[] => [
  file("0192f000-0000-7000-8000-00000000f001", "Tariff order 2026.pdf", 482_113, {}),
  file("0192f000-0000-7000-8000-00000000f002", "Meter readings March.xlsx", 96_400, { scan: "pending" }),
  file("0192f000-0000-7000-8000-00000000f003", "Circular 14.docx", 31_220, { reading: "reading" }),
  file("0192f000-0000-7000-8000-00000000f004", "scan.tiff", 2_400_000, { scan: "blocked" }),
];

let live = seed();
let trash: FileItem[] = [];

export const filesHandlers = [
  http.get(api("/files"), () => HttpResponse.json({ folder: null, path: [], items: live })),
  http.delete(api("/files/:id"), ({ params }) => {
    const found = live.find((f) => f.id === String(params.id));
    if (found === undefined) return HttpResponse.json({ code: "not_found", title: "Not found" }, { status: 404 });
    live = live.filter((f) => f !== found);
    trash = [{ ...found, trashedAt: new Date().toISOString() }, ...trash];
    return new HttpResponse(null, { status: 204 });
  }),
  http.post(api("/files/:action"), ({ params }) => {
    const id = String(params.action).replace(/:restore$/, "");
    const found = trash.find((f) => f.id === id);
    if (found === undefined) return HttpResponse.json({ code: "not_found", title: "Not found" }, { status: 404 });
    trash = trash.filter((f) => f !== found);
    const back = { ...found, trashedAt: null };
    live = [...live, back];
    return HttpResponse.json(back);
  }),
];
