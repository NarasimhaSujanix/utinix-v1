// Pieces the Knowledge pages share: source-type looks, document status chips, and adding files to
// a collection from the browser (POST /admin/v1/uploads, then POST /admin/v1/ingestions per file).
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import { useTheme } from "@mui/material/styles";
import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { INTAKE_ACCEPT, addFileToCollection, collectionKeys, type DocumentStatus } from "../../api/live/collections";
import type { IngestionAccepted } from "../../api/live/ingestions";
import { readQualityKeys } from "../../api/live/readQuality";
import type { SourceKind } from "../../api/types/knowledge";
import { Icon, StatusChip, Text } from "../../components";
import { toneColors, type Tone } from "../../theme";
import { uploadErrorText } from "./collectionForm";

export const SRC: Record<SourceKind, [string, Tone]> = {
  upload: ["upload", "pri"], sharepoint: ["cloud", "sec"], gdrive: ["cloud", "ok"], share: ["server", "warn"], eoffice: ["file", "pri"], web: ["globe", "sec"], dms: ["folder", "sec"], snow: ["book", "ok"], other: ["plug", "pri"],
};

export function SourceIcon({ kind, size = 36 }: { kind: SourceKind; size?: number }) {
  const theme = useTheme();
  const [bg, fg] = toneColors(theme.palette.mode, SRC[kind][1]);
  return <Box sx={{ width: size, height: size, borderRadius: "10px", bgcolor: bg, color: fg, display: "grid", placeItems: "center", flex: "none" }}><Icon name={SRC[kind][0]} fontSize="small" /></Box>;
}

export const DOC_STATUSES: readonly DocumentStatus[] = ["Live", "Processing", "Held", "Quarantined", "Failed"];

const DOC_TONE: Record<DocumentStatus, Tone> = { Live: "ok", Processing: "pri", Held: "warn", Quarantined: "err", Failed: "err" };

/** A status this build does not know still shows, in the neutral tone. */
export const docStatusTone = (s: string): Tone => (DOC_TONE as Record<string, Tone | undefined>)[s] ?? "mut";

export const docStatus = (s: string) => <StatusChip label={s} tone={docStatusTone(s)} />;

/** Where a person deals with a document in this state, when the console has a page for it. */
export const reviewPath = (s: string): string | null => (s === "Quarantined" ? "/knowledge/quarantine" : null);

/** A button that opens the file picker; the input itself is hidden, so the button is the keyboard path. */
export function FilePickButton({ label, onFiles, disabled = false, variant = "contained" }: { label: string; onFiles: (files: File[]) => void; disabled?: boolean; variant?: "contained" | "outlined" }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        accept={INTAKE_ACCEPT}
        aria-label={label}
        onChange={(e) => {
          const files = [...(e.target.files ?? [])];
          e.target.value = "";
          if (files.length) onFiles(files);
        }}
      />
      <Button variant={variant} disabled={disabled} startIcon={<Icon name="upload" fontSize="small" />} onClick={() => { input.current?.click(); }}>{label}</Button>
    </>
  );
}

export interface FileUpload {
  key: string;
  name: string;
  state: "waiting" | "uploading" | "queued" | "failed";
  error?: string;
}

/** One file to add, with its first day in force (YYYY-MM-DD) when the collection asks for one. */
export interface FileToAdd {
  file: File;
  effectiveFrom?: string;
}

type AddFile = (collectionId: string, file: File, effectiveFrom?: string) => Promise<IngestionAccepted>;

/**
 * Adds files one at a time, reporting each file's progress through `report`. Resolves true when
 * every file was stored and queued; a file that fails is reported with its error in words.
 */
export async function addFiles(
  collectionId: string,
  files: FileToAdd[],
  report: (batch: FileUpload[] | null, key: string, change: Partial<FileUpload>) => void,
  add: AddFile = addFileToCollection,
): Promise<boolean> {
  const batch = files.map(({ file }): FileUpload => ({ key: crypto.randomUUID(), name: file.name, state: "waiting" }));
  report(batch, "", {});
  let ok = true;
  for (const [i, { file, effectiveFrom }] of files.entries()) {
    const key = batch[i]?.key ?? "";
    report(null, key, { state: "uploading" });
    try {
      await add(collectionId, file, effectiveFrom);
      report(null, key, { state: "queued" });
    } catch (e) {
      ok = false;
      report(null, key, { state: "failed", error: uploadErrorText(e) });
    }
  }
  return ok;
}

/**
 * Adds files to a collection one at a time and keeps each file's progress. `run` resolves true when
 * every file was stored and queued; a file that fails keeps its error for the person to see.
 */
export function useCollectionUploads() {
  const client = useQueryClient();
  const [items, setItems] = useState<FileUpload[]>([]);
  const run = async (collectionId: string, files: (File | FileToAdd)[]): Promise<boolean> => {
    const ok = await addFiles(collectionId, files.map((f) => (f instanceof File ? { file: f } : f)), (batch, key, change) => {
      if (batch) setItems((all) => [...batch, ...all]);
      else setItems((all) => all.map((u) => (u.key === key ? { ...u, ...change } : u)));
    });
    // The new files are documents of the collection and readings on its Reading quality tab.
    await Promise.all([client.invalidateQueries({ queryKey: collectionKeys.all }), client.invalidateQueries({ queryKey: readQualityKeys.all })]);
    return ok;
  };
  const busy = items.some((u) => u.state === "waiting" || u.state === "uploading");
  return { items, busy, run };
}

const STATE_TEXT: Record<FileUpload["state"], [string, Tone]> = {
  waiting: ["Waiting", "mut"],
  uploading: ["Uploading", "pri"],
  queued: ["Added, being read", "ok"],
  failed: ["Not added", "err"],
};

/** Each file's progress. Announced politely, so a screen reader hears files finish. */
export function UploadList({ items }: { items: FileUpload[] }) {
  if (!items.length) return null;
  return (
    <Box component="ul" aria-live="polite" aria-label="Files being added" sx={{ listStyle: "none", m: 0, p: 0, display: "flex", flexDirection: "column", gap: 1 }}>
      {items.map((u) => (
        <Box component="li" key={u.key} sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap", fontSize: 13 }}>
          {u.state === "uploading" ? <CircularProgress size={14} aria-hidden /> : <Icon name="file" fontSize="small" />}
          <Box component="span" sx={{ flex: 1, minWidth: 160, overflowWrap: "anywhere" }}>{u.name}</Box>
          <StatusChip label={STATE_TEXT[u.state][0]} tone={STATE_TEXT[u.state][1]} />
          {u.error ? <Box sx={{ flexBasis: "100%" }}><Text muted>{u.error}</Text></Box> : null}
        </Box>
      ))}
    </Box>
  );
}
