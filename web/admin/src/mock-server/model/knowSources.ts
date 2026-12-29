// Knowledge sources (prototype know.js and p19.js, 22 Dec 2026): each source system is connected once
// with a read-only account; collections pick locations from it. Uploads need no sign-in. Utinix never
// writes back to a source. Credentials stay in the secrets vault: the mock keeps only their labels.
import type { SourceKind } from "../../api/types/knowledge";
import { D, type CollectionTuple } from "./db";

export interface KSrc { on: boolean; acct: string; idn: string; scope: string; perms: boolean; rot: string; test: string }
/** The systems a collection can read, in the order the Sources page lists them. */
export const KS_KINDS = ["sharepoint", "gdrive", "share", "eoffice", "dms", "snow", "web"] as const;
export type KsKind = (typeof KS_KINDS)[number];
export const KS_NAMES: Record<KsKind | "upload", string> = { sharepoint: "SharePoint / OneDrive", gdrive: "Google Drive", share: "Windows file share", eoffice: "NIC e-Office", dms: "Documentum", snow: "ServiceNow knowledge", web: "Websites", upload: "Uploads" };
export const KS_ABOUT: Record<KsKind, string> = {
  sharepoint: "Sites, libraries and folders, read with an app registration and a certificate.",
  gdrive: "Shared drives and folders, read with a service account.",
  share: "Paths on Windows file servers, read with a domain account.",
  eoffice: "File categories from e-Office, read with an API account issued by NIC.",
  dms: "Cabinets and folders, read with a read-only service user.",
  snow: "Knowledge-base articles, read with an integration user.",
  web: "Public or intranet pages, read on a schedule. Not searched live.",
};
export const KS_TEST: Record<KsKind, string> = {
  sharepoint: "7 sites visible · 4,210 files · permissions readable · 0 write rights",
  gdrive: "3 shared drives visible · 520 files · sharing readable · 0 write scopes",
  share: "Paths reachable · 2,311 files · NTFS permissions readable · read-only",
  eoffice: "2 file categories · 1,240 files · access rules readable",
  dms: "Cabinet Contracts · 230 files · permissions readable",
  snow: "640 articles · roles readable",
  web: "2 sites reachable · 64 pages found",
};

export const ksrc = (): Record<string, KSrc> => D.ksrc as Record<string, KSrc>;
export const ksOn = (k: string): boolean => k === "upload" || Boolean(ksrc()[k]?.on);
export const isKs = (k: string): k is KsKind => (KS_KINDS as readonly string[]).includes(k);

/** The kind of system a collection's source text names. */
export const kindOfText = (s: string): SourceKind =>
  /ServiceNow/.test(s) ? "snow" : /Documentum/.test(s) ? "dms" : /SharePoint/.test(s) ? "sharepoint" : /Google/.test(s) ? "gdrive"
    : /File share|share/.test(s) ? "share" : /e-Office/.test(s) ? "eoffice" : /Upload/.test(s) ? "upload" : /Web/.test(s) ? "web" : "other";

/** Collections reading from a system. */
export const ksColls = (k: string): [CollectionTuple, number][] => D.collections.map((c, i): [CollectionTuple, number] => [c, i]).filter(([c]) => kindOfText(c[8]) === k);
/** A collection can mirror its source's permissions when the source has them and Utinix reads them. */
export const canMirror = (c: CollectionTuple): boolean => {
  const k = kindOfText(c[8]);
  return k !== "upload" && k !== "web" && k !== "other" && Boolean(ksrc()[k]?.perms);
};

/** Assistants that search a collection, by collection index (D.asstColl, shared with the assistant page). */
export const asstColl = (): Record<string, number[]> => (D.asstColl ??= {}) as Record<string, number[]>;
export const collUsers = (i: number): string[] => Object.keys(asstColl()).filter((k) => asstColl()[k]?.includes(i));
