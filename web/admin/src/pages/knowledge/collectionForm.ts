// The new-collection form's rules, apart from the page so they can be tested on their own.
import { ApiError } from "../../api/client";
import type { CollectionWizard, NewCollection } from "../../api/live/collections";

export interface CollectionDraft {
  name: string;
  description: string;
  sensitivity: string;
  groups: string[];
}

export type DraftErrors = Partial<Record<"name" | "groups", string>>;

/** Internal when the server offers it, as most documents are; otherwise its first choice. */
export const startDraft = (w: CollectionWizard): CollectionDraft => ({
  name: "",
  description: "",
  sensitivity: w.sensitivities.includes("Internal") ? "Internal" : (w.sensitivities[0] ?? ""),
  groups: [],
});

export function validateDraft(d: CollectionDraft): DraftErrors {
  const errors: DraftErrors = {};
  if (!d.name.trim()) errors.name = "Give the collection a name.";
  if (!d.groups.length) errors.groups = "Choose at least one group. Only these groups can find its documents.";
  return errors;
}

/** Only the fields the server acts on; who creates it comes from the session (I-2). */
export const toNewCollection = (d: CollectionDraft): NewCollection => ({
  name: d.name.trim(),
  description: d.description.trim(),
  groups: d.groups,
  sensitivity: d.sensitivity,
});

/** The create call's problems, in words a knowledge owner can act on. */
export function createErrorText(e: Error): string {
  if (e instanceof ApiError) {
    if (e.status === 409) return "A collection with this name already exists. Choose another name.";
    if (e.status === 403) return "Only knowledge owners and platform admins can create collections.";
    if (e.status === 401) return "You are signed out. Sign in again, then create the collection.";
  }
  return e.message;
}
