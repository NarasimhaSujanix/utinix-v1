// Files added to a knowledge collection: the types offered, and what a refusal says.
import { chatFileError } from "lib/chatFileErrors";

/** What the file picker offers, as in the admin console. The server decides (Lens KNOWLEDGE). */
export const KNOWLEDGE_FILE_TYPES =
  ".pdf,.docx,.pptx,.xlsx,.txt,.md,.csv,.tsv,.png,.jpg,.jpeg,.html,.htm,.json,.xml";

const TYPE = "Lens cannot read files of this type.";
const LATER = "The file could not be stored now. Try again later.";

const MESSAGES: Partial<Record<string, string>> = {
  collection_not_found: "This collection is no longer open to you.",
  forbidden: "Only a knowledge owner can add documents here.",
  knowledge_unavailable: LATER,
  low_quality: "Lens was not sure enough of what it read.",
  storage_unavailable: LATER,
  too_large: "This file is too large. One file can be at most 200 MB.",
  too_many_pages: "This file has too many pages.",
  type_not_allowed: TYPE,
  unsupported_type: TYPE,
  upload_timeout: "The file did not arrive in time. Try again.",
};

/** The message for a code. The chat's texts are used where they fit, in this page's words. */
export const knowledgeFileError = (code: string): string =>
  (Object.hasOwn(MESSAGES, code) ? MESSAGES[code] : undefined) ??
  chatFileError(code).replaceAll("attach", "add").replaceAll("Attach", "Add");

/** Adds files one after another. A refused file does not stop the rest. */
export const addEach = async (
  files: File[],
  add: (file: File) => Promise<unknown>,
): Promise<{ added: number; refused: string[] }> => {
  const refused: string[] = [];
  for (const file of files) {
    try {
      await add(file);
    } catch (e) {
      refused.push(`${file.name}: ${knowledgeFileError(String((e as { code?: unknown } | null)?.code))}`);
    }
  }
  return { added: files.length - refused.length, refused };
};
