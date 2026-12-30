import { axiosInstance } from "services/axios/client";

// Utinix Files (contracts/openapi/chat.yaml, tag `files`), behind the server's UTINIX_FILES.
// With it on, files uploaded in the composer are kept at the top of the user's own space.

export type FileScan = "pending" | "clean" | "blocked";
export type FileReading = "reading" | "read" | "failed";

export interface FileItem {
  id: string;
  parentId?: string | null;
  kind: "folder" | "file";
  /** Masked at ingress (I-6). Rendered as text only. */
  name: string;
  access: "owner" | "edit" | "view";
  ownerIsMe: boolean;
  size?: number | null;
  mime?: string | null;
  scan?: FileScan | null;
  reading?: FileReading | null;
  shared: boolean;
  createdAt: string;
  updatedAt: string;
  trashedAt?: string | null;
}

export interface FolderListing {
  folder?: FileItem | null;
  path: FileItem[];
  items: FileItem[];
}

/** SWR key of the top of the user's space. */
export const FILES_KEY = "/files";

/** Moves an entry to the trash; it is deleted for good 30 days later. */
export const trashFile = async (id: string): Promise<void> => {
  await axiosInstance.delete(`/files/${encodeURIComponent(id)}`);
};

/** Brings an entry back out of the trash. */
export const restoreFile = async (id: string): Promise<void> => {
  await axiosInstance.post(`/files/${encodeURIComponent(id)}:restore`);
};

export type FileStatus = "scanning" | "reading" | "ready" | "failed";

/** One word for where a file is: the virus scan first, then Lens reading it into a chat. */
export const fileStatus = (f: FileItem): FileStatus => {
  if (f.scan === "blocked" || f.reading === "failed") return "failed";
  if (f.scan !== "clean") return "scanning";
  if (f.reading === "reading") return "reading";
  return "ready";
};

/** Whether the list should look again soon: something is still being scanned or read. */
export const anyBusy = (items: readonly FileItem[]): boolean =>
  items.some((f) => f.kind === "file" && (fileStatus(f) === "scanning" || fileStatus(f) === "reading"));

export const formatSize = (bytes: number | null | undefined): string => {
  if (bytes === null || bytes === undefined) return "";
  if (bytes < 1024) return `${String(bytes)} B`;
  if (bytes < 1_048_576) return `${String(Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1_048_576).toFixed(1)} MB`;
};
