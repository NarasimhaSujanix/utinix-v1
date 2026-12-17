// The terminal's prompt line: `utinix ›` and an input with history, Tab completion, a faint
// inline suggestion and a list of matching commands above it.
import { CircleStop, LoaderCircle } from "lucide-react";
import {
  useEffect,
  useId,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type Ref,
} from "react";
import type { CommandSpec } from "@/api/types";
import { Button, cn, Kbd } from "@/ui";
import { specText } from "./args";
import { CommandMarks } from "./CommandMarks";
import {
  commonPrefix,
  fillText,
  ghost,
  prefixCount,
  resolve,
  suggest,
  typedPart,
  type Suggestion,
} from "./complete";
import { Elapsed } from "./Elapsed";

export interface PromptHandle {
  focus: () => void;
}

interface Cycle {
  base: string; // what was typed before Tab started stepping through matches
  index: number;
}

interface Recall {
  index: number; // position in the history
  draft: string; // what was on the line before ↑
}

export function Prompt({
  ref,
  commands,
  value,
  onChange,
  onSubmit,
  history,
  runningSince,
  onCancel,
  onClearScreen,
}: {
  ref?: Ref<PromptHandle>;
  commands: readonly CommandSpec[];
  value: string;
  onChange: (value: string) => void;
  /** Returns false when the line was not taken (a command is still running): it stays put. */
  onSubmit: (line: string) => boolean;
  history: readonly string[];
  /** When the running command started (Date.now()), or null when the prompt is free. */
  runningSince: number | null;
  onCancel: () => void;
  onClearScreen: () => void;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const [cycle, setCycle] = useState<Cycle | null>(null);
  const [recall, setRecall] = useState<Recall | null>(null);
  const [dismissedFor, setDismissedFor] = useState<string | null>(null);
  const [focused, setFocused] = useState(false);
  const [atEnd, setAtEnd] = useState(true);

  useImperativeHandle(ref, () => ({ focus: () => input.current?.focus() }), []);

  // Tab is stepping through matches only while the line still shows the match it put there.
  const cycleList = useMemo(
    () => (cycle ? suggest(commands, cycle.base) : null),
    [commands, cycle],
  );
  const cycled = cycle && cycleList ? cycleList[cycle.index] : undefined;
  const cycling = cycled !== undefined && fillText(cycled.spec) === value;

  const list = useMemo(
    () => (cycling && cycleList ? cycleList : suggest(commands, value)),
    [commands, cycleList, cycling, value],
  );
  const rows = useMemo<Suggestion[]>(() => {
    if (list.length > 0) return list;
    const done = resolve(commands, value);
    return done ? [{ spec: done, text: specText(done) }] : [];
  }, [commands, list, value]);
  const hint = atEnd && !cycling && recall === null ? ghost(commands, value) : null;
  const open =
    focused && recall === null && value.trim() !== "" && rows.length > 0 && dismissedFor !== value;
  const activeIndex = cycling && cycle ? cycle.index : -1;

  useEffect(() => {
    if (activeIndex < 0) return;
    document.getElementById(`${id}-option-${activeIndex}`)?.scrollIntoView({ block: "nearest" });
  }, [activeIndex, id]);

  function put(next: string) {
    setAtEnd(true);
    onChange(next);
  }
  function edit(next: string) {
    setCycle(null);
    setRecall(null);
    setDismissedFor(null);
    put(next);
  }

  function complete(step: 1 | -1) {
    if (list.length === 0) return;
    if (cycling && cycle) {
      const index = (cycle.index + step + list.length) % list.length;
      const next = list[index];
      if (!next) return;
      setCycle({ base: cycle.base, index });
      put(fillText(next.spec));
      return;
    }
    const typed = typedPart(value);
    const starts = list.slice(0, prefixCount(list, value));
    const only = starts.length === 1 ? starts[0] : undefined;
    // One command starts this way: finish it. Unless it is already typed in full and other
    // commands match too ("restart" also finds "models restart"): then Tab steps through them.
    if (only && (only.text !== typed || list.length === 1)) {
      edit(fillText(only.spec));
      return;
    }
    if (starts.length > 1) {
      const shared = commonPrefix(starts.map((entry) => entry.text));
      if (shared.length > typed.length) {
        edit(shared);
        return;
      }
    }
    // Nothing more that every match shares: step through the matches one Tab at a time.
    const index = step === -1 ? list.length - 1 : only ? 1 : 0;
    const first = list[index];
    if (!first) return;
    setRecall(null);
    setDismissedFor(null);
    setCycle({ base: value, index });
    put(fillText(first.spec));
  }

  function recallStep(step: 1 | -1) {
    if (history.length === 0) return;
    if (recall === null) {
      if (step === 1) return;
      const index = history.length - 1;
      setCycle(null);
      setRecall({ index, draft: value });
      put(history[index] ?? "");
      return;
    }
    const index = recall.index + step;
    if (index < 0) return;
    if (index >= history.length) {
      setRecall(null);
      put(recall.draft);
      return;
    }
    setRecall({ ...recall, index });
    put(history[index] ?? "");
  }

  function submit() {
    if (!onSubmit(value)) return;
    setCycle(null);
    setRecall(null);
    setDismissedFor(null);
    setAtEnd(true);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    const field = event.currentTarget;
    const nothingSelected = field.selectionStart === field.selectionEnd;
    if (event.ctrlKey && !event.metaKey && !event.altKey) {
      const key = event.key.toLowerCase();
      if (key === "c" && nothingSelected) {
        event.preventDefault();
        if (runningSince !== null) onCancel();
        else edit("");
      } else if (key === "l") {
        event.preventDefault();
        onClearScreen();
      } else if (key === "u") {
        event.preventDefault();
        edit("");
      }
      return;
    }
    switch (event.key) {
      case "Enter":
        event.preventDefault();
        submit();
        break;
      case "Tab":
        // An empty prompt lets Tab move on to the next control, as it does everywhere else.
        if (value.trim() === "" || event.altKey || event.metaKey) return;
        event.preventDefault();
        complete(event.shiftKey ? -1 : 1);
        break;
      case "ArrowUp":
        event.preventDefault();
        recallStep(-1);
        break;
      case "ArrowDown":
        event.preventDefault();
        recallStep(1);
        break;
      case "ArrowRight":
      case "End":
        if (hint && hint.accept !== "" && field.selectionStart === value.length) {
          event.preventDefault();
          edit(value + hint.accept);
        }
        break;
      case "Escape":
        if (cycling && cycle) {
          event.preventDefault();
          setCycle(null);
          setDismissedFor(cycle.base);
          put(cycle.base);
        } else if (open) {
          event.preventDefault();
          setDismissedFor(value);
        } else if (value !== "") {
          event.preventDefault();
          edit("");
        }
        break;
      default:
    }
  }

  return (
    <div className="group relative shrink-0 border-t border-line">
      {open && (
        <div className="absolute inset-x-2 bottom-full z-20 mb-1.5 max-w-3xl animate-in overflow-hidden rounded-md border border-line bg-raised shadow-pop">
          <ul
            id={`${id}-list`}
            role="listbox"
            aria-label="Matching commands"
            className="max-h-64 overflow-y-auto p-1"
          >
            {rows.map((row, index) => (
              <li
                key={row.spec.id}
                id={`${id}-option-${index}`}
                role="option"
                aria-selected={index === activeIndex}
                // Keep the caret in the prompt: the click fills the line, it does not move focus.
                onMouseDown={(event) => {
                  event.preventDefault();
                }}
                onClick={() => {
                  edit(fillText(row.spec));
                  input.current?.focus();
                }}
                className={cn(
                  "flex h-8 cursor-pointer items-center gap-3 rounded-sm px-2 hover:bg-hover",
                  index === activeIndex && "bg-hover",
                )}
              >
                <span className="mono shrink-0 text-xs whitespace-pre text-ink">
                  {row.text}
                  {row.spec.takes !== null && (
                    <span className="text-ink-3"> {row.spec.takes}</span>
                  )}
                </span>
                <span className="min-w-0 flex-1 truncate text-xs text-ink-2">{row.spec.title}</span>
                <CommandMarks spec={row.spec} />
                <span className="shrink-0 text-2xs text-ink-3">{row.spec.group}</span>
              </li>
            ))}
          </ul>
          <div className="flex h-7 items-center gap-3 border-t border-line px-2.5 text-2xs text-ink-3">
            {list.length > 0 ? (
              <>
                <span className="tnum">
                  {rows.length} {rows.length === 1 ? "match" : "matches"}
                </span>
                <span className="flex-1" />
                <span className="flex items-center gap-1.5">
                  <Kbd>Tab</Kbd> complete
                </span>
                <span className="flex items-center gap-1.5">
                  <Kbd>↵</Kbd> run
                </span>
                <span className="flex items-center gap-1.5">
                  <Kbd>Esc</Kbd> hide
                </span>
              </>
            ) : (
              <span>
                {rows[0]?.spec.takes == null
                  ? "Press Enter to run it."
                  : `Takes ${rows[0].spec.takes}. Quote an argument that has spaces to keep it as one.`}
              </span>
            )}
          </div>
        </div>
      )}

      <div className="flex h-11 items-center gap-2 px-3">
        <label
          htmlFor={`${id}-input`}
          className="mono shrink-0 text-xs text-ink-3 select-none group-focus-within:text-ink"
        >
          utinix ›
        </label>
        <div className="relative min-w-0 flex-1">
          {hint && (hint.accept !== "" || hint.hint !== "") && (
            <div
              aria-hidden
              className="mono pointer-events-none absolute inset-0 flex items-center overflow-hidden text-xs whitespace-pre"
            >
              <span className="invisible">{value}</span>
              <span className="text-ink-4">
                {hint.accept}
                {hint.hint}
              </span>
            </div>
          )}
          <input
            ref={input}
            id={`${id}-input`}
            type="text"
            role="combobox"
            aria-expanded={open}
            aria-controls={`${id}-list`}
            aria-autocomplete="both"
            aria-activedescendant={activeIndex >= 0 ? `${id}-option-${activeIndex}` : undefined}
            aria-describedby={runningSince === null ? `${id}-keys` : undefined}
            value={value}
            spellCheck={false}
            autoComplete="off"
            autoCapitalize="off"
            autoCorrect="off"
            placeholder={runningSince === null ? "Type a command, for example status" : "Type the next command"}
            onChange={(event) => {
              edit(event.target.value);
              setAtEnd(event.target.selectionStart === event.target.value.length);
            }}
            onSelect={(event) => {
              const field = event.currentTarget;
              setAtEnd(
                field.selectionStart === field.value.length &&
                  field.selectionEnd === field.value.length,
              );
            }}
            onKeyDown={onKeyDown}
            onFocus={() => {
              setFocused(true);
            }}
            onBlur={() => {
              setFocused(false);
            }}
            className="mono relative block h-11 w-full bg-transparent text-xs text-ink outline-none placeholder:text-ink-4"
          />
        </div>
        {runningSince !== null ? (
          <div className="flex shrink-0 items-center gap-2 text-xs text-ink-3">
            <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
            <span className="tnum" role="status">
              Running <Elapsed key={runningSince} since={runningSince} />
            </span>
            <Button size="sm" variant="ghost" icon={CircleStop} onClick={onCancel}>
              Cancel
            </Button>
          </div>
        ) : (
          <div
            id={`${id}-keys`}
            className="hidden shrink-0 items-center gap-3 text-2xs text-ink-3 lg:flex"
          >
            <span className="flex items-center gap-1.5">
              <Kbd>Tab</Kbd> complete
            </span>
            <span className="flex items-center gap-1.5">
              <Kbd>↑</Kbd>
              <Kbd>↓</Kbd> history
            </span>
            <span className="flex items-center gap-1.5">
              <Kbd>Ctrl</Kbd>
              <Kbd>L</Kbd> clear
            </span>
          </div>
        )}
      </div>
    </div>
  );
}
