// The terminal: every `utinix` command, typed. One scrollback; each command is echoed, then its
// output streams in. The reference on the right lists what can be run.
import { Eraser, PanelRightClose, PanelRightOpen } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { useCommands } from "@/api/hooks";
import type { CommandSpec } from "@/api/types";
import { findSpec, needsArgument, specText, splitArgs } from "@/features/terminal/args";
import { CommandReference } from "@/features/terminal/CommandReference";
import { fillText, helpText } from "@/features/terminal/complete";
import { ConfirmCommand, type CommandRequest } from "@/features/terminal/ConfirmCommand";
import { Prompt, type PromptHandle } from "@/features/terminal/Prompt";
import { session, useSession } from "@/features/terminal/session";
import { useFillHeight } from "@/features/terminal/useFillHeight";
import { Button, IconButton, Mono, PageHeader } from "@/ui";
import { sgr, XTerm, type XTermHandle } from "@/ui/XTerm";

const NO_COMMANDS: readonly CommandSpec[] = [];

export default function TerminalPage() {
  const commands = useCommands();
  const specs = commands.data ?? NO_COMMANDS;
  // Only the session is read here, not the job store: output streams into xterm without
  // re-rendering the page for every chunk.
  const { running, since: runningSince, history } = useSession();

  const [line, setLine] = useState("");
  const [pending, setPending] = useState<CommandRequest | null>(null);
  const [panelOpen, setPanelOpen] = useState(true);
  const term = useRef<XTermHandle>(null);
  const prompt = useRef<PromptHandle>(null);
  const [body, height] = useFillHeight<HTMLDivElement>();

  // Show what the session has printed so far, then follow it.
  useEffect(() => {
    const terminal = term.current;
    if (!terminal) return;
    terminal.clear();
    terminal.write(session.transcript());
    return session.attach((data) => {
      if (data === null) terminal.clear();
      else terminal.write(data);
    });
  }, []);

  useEffect(() => {
    prompt.current?.focus();
  }, []);

  const execute = useCallback((args: string[]) => {
    session.echo(args);
    term.current?.scrollToBottom();
    void session.run(args);
  }, []);

  /** Run a list of arguments, asking first when the command changes something. */
  const start = useCallback(
    (args: string[]): boolean => {
      if (session.get().running !== null) {
        toast("A command is still running", {
          description: "Wait for it to finish, or cancel it with Ctrl C.",
        });
        return false;
      }
      const spec = findSpec(specs, args);
      if (spec?.mutating === true) setPending({ title: spec.title, args, slow: spec.slow });
      else execute(args);
      return true;
    },
    [execute, specs],
  );

  function submit(raw: string): boolean {
    const text = raw.trim().replace(/^utinix(\s+|$)/, "");
    if (raw.trim() === "") return true;
    const split = splitArgs(text);
    if (!split.ok) {
      session.print(`${sgr.dim("utinix ›")} ${text}`);
      session.print(sgr.down(`${split.error} Nothing was run.`));
      session.remember(text);
      setLine("");
      return true;
    }
    const args = split.args;
    const only = args.length === 1 ? args[0] : undefined;
    if (only === "clear") {
      session.clear();
    } else if (args.length === 0 || only === "help") {
      session.echo(["help"]);
      if (commands.data) session.print(`${helpText(commands.data)}\n`);
      else if (commands.isError) session.print(sgr.down(`The command list did not load: ${commands.error.message}\n`));
      else session.print(sgr.dim("The command list is still loading.\n"));
    } else if (!start(args)) {
      return false;
    }
    if (text !== "") session.remember(text);
    setLine("");
    return true;
  }

  function fill(spec: CommandSpec) {
    setLine(fillText(spec));
    prompt.current?.focus();
  }

  function runFromReference(spec: CommandSpec) {
    // A command that needs an argument cannot run from a click: put it on the prompt instead.
    if (needsArgument(spec)) {
      fill(spec);
      return;
    }
    if (start([...spec.args])) session.remember(specText(spec));
    prompt.current?.focus();
  }

  return (
    <div className="flex flex-col">
      <PageHeader
        title="Terminal"
        subtitle={
          <>
            Runs <Mono>cli/utinix</Mono> on this machine, exactly as typed in a shell. Commands that
            change what is running ask first.
          </>
        }
        actions={
          <>
            <Button
              variant="ghost"
              icon={Eraser}
              onClick={() => {
                session.clear();
                prompt.current?.focus();
              }}
            >
              Clear
            </Button>
            <IconButton
              icon={panelOpen ? PanelRightClose : PanelRightOpen}
              label={panelOpen ? "Hide the command list" : "Show the command list"}
              aria-expanded={panelOpen}
              onClick={() => {
                setPanelOpen((open) => !open);
              }}
            />
          </>
        }
      />

      <div
        ref={body}
        style={{ height: height ?? "calc(100dvh - 12rem)" }}
        className="flex min-h-0 gap-4"
      >
        <section
          aria-label="Terminal"
          className="flex min-w-0 flex-1 flex-col rounded-lg border border-line bg-surface"
        >
          {/* A click in the output goes to the prompt, as in a terminal; a drag still selects
              text to copy. The prompt itself is the keyboard path, so no key handler here. */}
          <div
            className="min-h-0 flex-1 overflow-hidden rounded-t-lg"
            onMouseUp={() => {
              if (window.getSelection()?.isCollapsed !== false) prompt.current?.focus();
            }}
          >
            <XTerm ref={term} label="Terminal output" surface="surface" scrollback={20_000} />
          </div>
          <Prompt
            ref={prompt}
            commands={specs}
            value={line}
            onChange={setLine}
            onSubmit={submit}
            history={history}
            runningSince={runningSince}
            onCancel={() => {
              void session.cancel();
            }}
            onClearScreen={session.clear}
          />
        </section>
        {panelOpen && (
          <CommandReference onFill={fill} onRun={runFromReference} busy={running !== null} />
        )}
      </div>

      <ConfirmCommand
        request={pending}
        onClose={() => {
          setPending(null);
          prompt.current?.focus();
        }}
        onConfirm={(request) => {
          execute(request.args);
        }}
      />
    </div>
  );
}
