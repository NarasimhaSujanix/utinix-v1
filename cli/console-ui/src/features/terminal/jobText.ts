// How a job reads as text, in the dock and in the terminal, and how one is cancelled.
import { postJson } from "@/api/client";
import { ms } from "@/lib/format";
import type { LiveJob } from "@/lib/jobs";
import { sgr } from "@/ui/XTerm";
import { commandText } from "./args";

/** The line printed above a job's output. */
export function echoLine(args: readonly string[]): string {
  return `${sgr.dim("utinix ›")} ${sgr.bold(commandText(args))}\n`;
}

/** The line printed under a finished job: why it could not run, or its exit code and time. */
export function exitLine(job: LiveJob): string {
  if (job.error !== null) return `${sgr.down(job.error)}\n`;
  const took = job.ms === null ? "" : sgr.dim(` · ${ms(job.ms)}`);
  const code = `exit ${String(job.code ?? "?")}`;
  return `${job.code === 0 ? sgr.dim(code) : sgr.down(code)}${took}\n`;
}

/** Ask the server to stop a running job. Resolves to an error message, or null when it worked. */
export async function cancelJob(job: LiveJob): Promise<string | null> {
  if (job.id === null) return "The command has not started yet.";
  try {
    const answer = await postJson<{ ok: boolean }>(
      `/api/v2/jobs/${encodeURIComponent(job.id)}/cancel`,
      {},
    );
    return answer.ok ? null : "The server could not cancel it; it may have just finished.";
  } catch (error) {
    return error instanceof Error ? error.message : String(error);
  }
}
