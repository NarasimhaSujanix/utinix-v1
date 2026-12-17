// Completion for the terminal prompt. Pure functions over the command list, so the rules are in
// one place: what is suggested, what Tab fills in, and what the faint text after the caret says.
import type { CommandSpec } from "@/api/types";
import { specText } from "./args";

export interface Suggestion {
  spec: CommandSpec;
  text: string; // "models restart"
}

/** What the user has typed, without leading spaces or a leading `utinix`. */
export function typedPart(line: string): string {
  return line.replace(/^\s+/, "").replace(/^utinix\s+/, "");
}

function everyWordStarts(typed: readonly string[], target: readonly string[]): boolean {
  return typed.every((word) => target.some((part) => part.startsWith(word)));
}

/** Commands for a line, best first: those that start with what was typed, in the server's order;
 * then those whose words start with every typed word ("restart" finds "models restart"). Only
 * when neither finds anything are titles searched ("freeze" finds "pause"). Once a command is
 * spelled out and its arguments have begun, there is nothing left to suggest. */
export function suggest(commands: readonly CommandSpec[], line: string): Suggestion[] {
  const typed = typedPart(line).toLowerCase();
  if (typed.trim() === "") return [];
  const done = resolve(commands, line);
  if (done && typedPart(line) !== specText(done)) return [];
  const words = typed.split(/\s+/).filter((word) => word !== "");
  const starts: Suggestion[] = [];
  const contains: Suggestion[] = [];
  const titled: Suggestion[] = [];
  for (const spec of commands) {
    const text = specText(spec);
    const lower = text.toLowerCase();
    if (lower.startsWith(typed)) starts.push({ spec, text });
    else if (everyWordStarts(words, lower.split(/[\s-]+/))) contains.push({ spec, text });
    else if (everyWordStarts(words, spec.title.toLowerCase().split(/[^a-z0-9]+/))) {
      titled.push({ spec, text });
    }
  }
  return starts.length + contains.length > 0 ? [...starts, ...contains] : titled;
}

/** How many of the suggestions start with what was typed (they are listed first). */
export function prefixCount(suggestions: readonly Suggestion[], line: string): number {
  const typed = typedPart(line).toLowerCase();
  return suggestions.filter((entry) => entry.text.toLowerCase().startsWith(typed)).length;
}

/** The command a line has already spelled out in full, with or without arguments after it. */
export function resolve(commands: readonly CommandSpec[], line: string): CommandSpec | undefined {
  const typed = typedPart(line);
  let best: CommandSpec | undefined;
  for (const spec of commands) {
    const text = specText(spec);
    if (typed !== text && !typed.startsWith(`${text} `)) continue;
    if (!best || spec.args.length > best.args.length) best = spec;
  }
  return best;
}

export function commonPrefix(texts: readonly string[]): string {
  const first = texts[0];
  if (first === undefined) return "";
  let length = first.length;
  for (const text of texts) {
    let index = 0;
    while (index < length && index < text.length && text[index] === first[index]) index++;
    length = index;
  }
  return first.slice(0, length);
}

/** A command as it is put on the prompt: with a trailing space when an argument must follow. */
export function fillText(spec: CommandSpec): string {
  return spec.takes === null ? specText(spec) : `${specText(spec)} `;
}

/** The faint text after the caret: the rest of the best match, then the argument it takes.
 * `accept` is the part that → takes; the argument hint is never typed for the user. */
export function ghost(
  commands: readonly CommandSpec[],
  line: string,
): { accept: string; hint: string } {
  const typed = typedPart(line);
  if (typed === "") return { accept: "", hint: "" };
  // Case matters here: what is accepted is typed text plus the rest, and must be a real command.
  const match = commands.find((spec) => specText(spec).startsWith(typed));
  if (match) {
    const rest = specText(match).slice(typed.length);
    return { accept: rest, hint: match.takes === null ? "" : ` ${match.takes}` };
  }
  const done = resolve(commands, line);
  if (done && done.takes !== null && typed === `${specText(done)} `) {
    return { accept: "", hint: done.takes };
  }
  return { accept: "", hint: "" };
}

/** The reference `help` prints: every command under its group, with its title. */
export function helpText(commands: readonly CommandSpec[]): string {
  // One column for the commands, as wide as the longest of them up to a limit: a few long
  // argument hints push their own title right instead of pushing every title right.
  const width = Math.min(
    26,
    commands.reduce(
      (max, spec) =>
        Math.max(max, specText(spec).length + (spec.takes === null ? 0 : spec.takes.length + 1)),
      0,
    ),
  );
  const lines: string[] = [];
  let group = "";
  for (const spec of commands) {
    if (spec.group !== group) {
      if (group !== "") lines.push("");
      group = spec.group;
      lines.push(group);
    }
    const text = spec.takes === null ? specText(spec) : `${specText(spec)} ${spec.takes}`;
    lines.push(`  ${text.padEnd(width + 2)}${spec.title}`);
  }
  return lines.join("\n");
}
