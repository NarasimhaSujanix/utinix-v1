// What a user reads when a file attached to a chat could not be used: one message per code of
// ChatFile.error in contracts/openapi/chat.yaml. The codes come from Lens and the virus scan.

const OUTAGE = "This file could not be read because a service was down. Try again later.";
const DAMAGED = "This file is damaged. Open it to check it, save it again, then attach the new copy.";
const BLOCKED = "The virus scan blocked this file.";
const NO_TEXT = "No readable text was found in this file.";
const UNREAD = "The text in this file could not be read.";
const TYPE = "Files of this type cannot be read in chat. Try a PDF, Word or text file.";

const messages = {
  archive_not_supported: "ZIP and other archive files cannot be read. Attach the files inside it one by one.",
  blocked_by_scan: BLOCKED,
  chunk_invalid: UNREAD,
  corrupt: DAMAGED,
  dependency_unavailable: OUTAGE,
  empty_document: NO_TEXT,
  encrypted: "This file is password-protected. Remove the password, then attach it again.",
  extraction_failed: UNREAD,
  file_corrupt: "This file was damaged while it was stored. Attach it again.",
  file_missing: "This file is no longer stored. Attach it again.",
  injection_suspected: "This file has text that looks like hidden instructions to the assistant, so it was not used.",
  low_quality: "The text in this file is not clear enough to read. Try a sharper scan.",
  macros_present: "This file has macros or scripts. Save a copy without them, then attach that.",
  malware_found: BLOCKED,
  no_text_found: NO_TEXT,
  personal_data: UNREAD, // a hold for knowledge owners; a chat file never gets it
  scanner_unavailable: OUTAGE,
  signatures_stale: OUTAGE,
  timeout: "Reading this file took too long. Try a shorter file.",
  too_large: "This file is too large to read in chat. Try a smaller file.",
  too_many_pages: "This file has too many pages. A chat file can have at most 50.",
  type_mismatch: "This file's name does not match its content. Check the file, then attach it again.",
  type_not_allowed: TYPE,
  undecodable: "The text in this file uses an encoding that cannot be read. Save it as UTF-8 or PDF.",
  unsupported_type: TYPE,
} as const;

/** The message for a code. A code this build does not know still gets a message, never a blank. */
export const chatFileError = (code: string): string =>
  Object.hasOwn(messages, code)
    ? messages[code as keyof typeof messages]
    : "This file could not be read.";
