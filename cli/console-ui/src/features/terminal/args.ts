// Turning a typed line into the argument list `POST /api/v2/run` takes, and back into text.
// The server runs `cli/utinix` with the list as given (no shell), so quoting is done here.
import type { CommandSpec } from "@/api/types";

export type Split = { ok: true; args: string[] } | { ok: false; error: string };

/** Split a line the way a shell would: spaces separate, single quotes are literal, double quotes
 * allow \" and \\, and a backslash outside quotes takes the next character as it is. */
export function splitArgs(line: string): Split {
  const args: string[] = [];
  let current = "";
  let started = false;
  let quote: '"' | "'" | null = null;
  for (let index = 0; index < line.length; index++) {
    const char = line.charAt(index);
    if (quote === "'") {
      if (char === "'") quote = null;
      else current += char;
    } else if (quote === '"') {
      const next = line.charAt(index + 1);
      if (char === "\\" && (next === '"' || next === "\\")) {
        current += next;
        index++;
      } else if (char === '"') quote = null;
      else current += char;
    } else if (char === "'" || char === '"') {
      quote = char;
      started = true;
    } else if (char === "\\" && index + 1 < line.length) {
      current += line.charAt(index + 1);
      started = true;
      index++;
    } else if (/\s/.test(char)) {
      if (started || current !== "") args.push(current);
      current = "";
      started = false;
    } else {
      current += char;
    }
  }
  if (quote !== null) return { ok: false, error: `Unclosed ${quote} quote.` };
  if (started || current !== "") args.push(current);
  return { ok: true, args };
}

function quoteArg(arg: string): string {
  if (/^[\w@%+=:,./-]+$/.test(arg)) return arg;
  return `'${arg.replaceAll("'", "'\\''")}'`;
}

/** The argument list as one would type it: `ask 'what is a tariff?'`. */
export function commandText(args: readonly string[]): string {
  return args.map(quoteArg).join(" ");
}

/** The words of a command as it is typed and matched: "models restart". */
export function specText(spec: CommandSpec): string {
  return spec.args.join(" ");
}

/** Whether a command cannot run as it stands: its hint names an argument outside [brackets].
 * "NAME [N]" and "[-a NAME] TEXT" need one; "[N]" and "[NAME ...]" do not. */
export function needsArgument(spec: CommandSpec): boolean {
  return spec.takes !== null && spec.takes.replace(/\[[^\]]*\]/g, "").trim() !== "";
}

/** The command a list of arguments belongs to: the longest one whose words they start with. */
export function findSpec(
  commands: readonly CommandSpec[],
  args: readonly string[],
): CommandSpec | undefined {
  let best: CommandSpec | undefined;
  for (const spec of commands) {
    if (spec.args.length > args.length) continue;
    if (!spec.args.every((word, index) => args[index] === word)) continue;
    if (!best || spec.args.length > best.args.length) best = spec;
  }
  return best;
}

/** Commands in the order the server lists them, under their group. */
export function byGroup(commands: readonly CommandSpec[]): [string, CommandSpec[]][] {
  const groups = new Map<string, CommandSpec[]>();
  for (const spec of commands) {
    const list = groups.get(spec.group);
    if (list) list.push(spec);
    else groups.set(spec.group, [spec]);
  }
  return [...groups];
}
