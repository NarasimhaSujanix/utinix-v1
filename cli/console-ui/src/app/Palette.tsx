// The command palette (⌘K / Ctrl K): jump to a page, a layer or a document, act on a service, or
// run any utinix command, without leaving the keyboard.
import { Command } from "cmdk";
import { ChevronRight, CornerDownLeft, FileText, Search, type LucideIcon } from "lucide-react";
import { Dialog } from "radix-ui";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { useCommands, useOverview, useSpecs } from "@/api/hooks";
import type { CommandSpec, DocRef, Service, ServiceAction } from "@/api/types";
import {
  ACTION_ORDER,
  ConfirmServiceAction,
  needsConfirm,
  runAction,
  SERVICE_ACTION,
  ServiceState,
  type ServiceRequest,
} from "@/features/services/ServiceControls";
import { commandText, needsArgument, specText, splitArgs } from "@/features/terminal/args";
import { CommandMarks } from "@/features/terminal/CommandMarks";
import { ConfirmCommand, type CommandRequest } from "@/features/terminal/ConfirmCommand";
import { jobs } from "@/lib/jobs";
import { LAYERS, RUN_LABEL, runTone } from "@/lib/layers";
import { Kbd, StatusDot } from "@/ui";
import { NAV } from "./nav";

const GROUP =
  "[&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:pt-3 [&_[cmdk-group-heading]]:pb-1";

async function runCommand(args: string[]): Promise<void> {
  const job = await jobs.run(args);
  if (job.state === "failed") {
    toast.error(`utinix ${commandText(args)} failed`, {
      description: job.error ?? `Exit code ${String(job.code)}. The output is in the dock.`,
    });
  }
}

function docHref(path: string): string {
  return `/specs/doc/${path.split("/").map(encodeURIComponent).join("/")}`;
}

/** One row. `value` is what the filter matches and must be unique in the list. */
function Row({
  value,
  keywords,
  icon: Icon,
  onSelect,
  disabled = false,
  children,
  trailing,
}: {
  value: string;
  keywords?: string[];
  icon: LucideIcon;
  onSelect: () => void;
  disabled?: boolean;
  children: ReactNode;
  trailing?: ReactNode;
}) {
  return (
    <Command.Item
      value={value}
      {...(keywords ? { keywords } : {})}
      disabled={disabled}
      onSelect={onSelect}
      className="flex h-9 cursor-pointer items-center gap-2.5 rounded-md px-2.5 text-sm text-ink-2 data-[disabled=true]:cursor-default data-[disabled=true]:text-ink-3 data-[selected=true]:bg-hover data-[selected=true]:text-ink"
    >
      <Icon className="size-4 shrink-0 text-ink-3" strokeWidth={1.75} aria-hidden />
      <span className="flex min-w-0 flex-1 items-center gap-2.5">{children}</span>
      {trailing !== undefined && (
        <span className="flex shrink-0 items-center gap-1.5 text-xs text-ink-3">{trailing}</span>
      )}
    </Command.Item>
  );
}

function Heading({ children }: { children: ReactNode }) {
  return <span className="eyebrow">{children}</span>;
}

/** "g l" as keys: G then L. */
function KeyHint({ keys }: { keys: string }) {
  const [first, second] = keys.toUpperCase().split(" ");
  return (
    <>
      <Kbd>{first}</Kbd>
      <span className="text-2xs text-ink-4">then</span>
      <Kbd>{second}</Kbd>
    </>
  );
}

function Note({ children, tone }: { children: ReactNode; tone?: "down" }) {
  return (
    <div className={`px-2.5 py-1.5 text-xs ${tone === "down" ? "text-down" : "text-ink-3"}`}>
      {children}
    </div>
  );
}

function FooterKey({ keys, children }: { keys: ReactNode; children: ReactNode }) {
  return (
    <span className="flex items-center gap-1.5">
      {keys}
      {children}
    </span>
  );
}

/** The second step for a command that takes a free argument: type it, Enter runs. */
function ArgumentStep({
  spec,
  onRun,
  onBack,
}: {
  spec: CommandSpec;
  onRun: (args: string[]) => void;
  onBack: () => void;
}) {
  const [text, setText] = useState("");
  const split = splitArgs(text);
  const required = needsArgument(spec);
  const ready = split.ok && (split.args.length > 0 || !required);
  const takes = spec.takes ?? "ARGUMENT";

  return (
    <Command label={`Argument for utinix ${specText(spec)}`} shouldFilter={false}>
      <div className="flex h-12 items-center gap-2.5 border-b border-line px-4">
        <span className="mono shrink-0 text-sm text-ink-2">utinix {specText(spec)} ›</span>
        <Command.Input
          autoFocus
          value={text}
          onValueChange={setText}
          placeholder={takes}
          spellCheck={false}
          onKeyDown={(event) => {
            if (event.key === "Backspace" && text === "") {
              event.preventDefault();
              onBack();
            }
          }}
          className="mono h-12 min-w-0 flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-ink-4"
        />
      </div>
      <Command.List className="p-1.5">
        <Row
          value="run"
          icon={CornerDownLeft}
          disabled={!ready}
          onSelect={() => {
            if (split.ok && ready) onRun([...spec.args, ...split.args]);
          }}
          trailing={<CommandMarks spec={spec} />}
        >
          {split.ok && ready ? (
            <>
              <span className="shrink-0">Run</span>
              <span className="mono truncate text-xs text-ink">
                utinix {commandText([...spec.args, ...split.args])}
              </span>
            </>
          ) : (
            <span className="truncate">
              {split.ok ? `Type ${takes}, then press Enter.` : split.error}
            </span>
          )}
        </Row>
        <Note>
          {spec.title}. {required ? "" : "The argument is optional. "}Words are separate arguments;
          quote text that has spaces to keep it as one.
        </Note>
      </Command.List>
      <footer className="flex h-9 items-center gap-4 border-t border-line px-3 text-2xs text-ink-3">
        <FooterKey keys={<Kbd>↵</Kbd>}>run</FooterKey>
        <FooterKey keys={<Kbd>esc</Kbd>}>back</FooterKey>
      </footer>
    </Command>
  );
}

function Browse({
  onGo,
  onService,
  onCommand,
}: {
  onGo: (to: string) => void;
  onService: (service: Service, action: ServiceAction) => void;
  onCommand: (spec: CommandSpec) => void;
}) {
  const overview = useOverview();
  const commands = useCommands();
  const specs = useSpecs();
  const [search, setSearch] = useState("");
  const services = overview.data?.services ?? [];
  const documents: DocRef[] = specs.data ? [...specs.data.adrs, ...specs.data.docs] : [];

  return (
    <Command label="Command palette" loop>
      <div className="flex h-12 items-center gap-2.5 border-b border-line px-4">
        <Search className="size-4 shrink-0 text-ink-3" strokeWidth={1.75} aria-hidden />
        <Command.Input
          autoFocus
          value={search}
          onValueChange={setSearch}
          placeholder="Search pages, layers, services, commands and documents"
          spellCheck={false}
          className="h-12 min-w-0 flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-ink-3"
        />
      </div>
      <Command.List className="max-h-[min(27rem,62vh)] scroll-py-2 overflow-y-auto p-1.5">
        <Command.Empty className="px-3 py-10 text-center text-sm text-ink-3">
          Nothing matches “{search}”.
        </Command.Empty>

        <Command.Group heading={<Heading>Go to</Heading>} className={GROUP}>
          {NAV.map((item) => (
            <Row
              key={item.to}
              value={`Go to ${item.label}`}
              keywords={[item.hint, item.group]}
              icon={item.icon}
              onSelect={() => {
                onGo(item.to);
              }}
              trailing={<KeyHint keys={item.keys} />}
            >
              <span className="shrink-0">{item.label}</span>
              <span className="truncate text-xs text-ink-3">{item.hint}</span>
            </Row>
          ))}
        </Command.Group>

        <Command.Group heading={<Heading>Layers</Heading>} className={GROUP}>
          {LAYERS.map((layer) => {
            const summary = overview.data?.layers.find((entry) => entry.id === layer.id);
            return (
              <Row
                key={layer.id}
                value={`Layer ${layer.short}`}
                keywords={[layer.id, ...(summary ? summary.owners : [])]}
                icon={layer.icon}
                onSelect={() => {
                  onGo(`/layers/${layer.id}`);
                }}
                trailing={
                  summary && (
                    <>
                      <StatusDot tone={runTone(summary.run)} />
                      {RUN_LABEL[summary.run]}
                    </>
                  )
                }
              >
                <span className="shrink-0">{layer.short}</span>
                {summary && <span className="truncate text-xs text-ink-3">{summary.purpose}</span>}
              </Row>
            );
          })}
        </Command.Group>

        {services.length > 0 && (
          <Command.Group heading={<Heading>Services</Heading>} className={GROUP}>
            {services.flatMap((service) =>
              ACTION_ORDER.filter((action) => service.actions.includes(action)).map((action) => (
                <Row
                  key={`${service.id}:${action}`}
                  value={`${SERVICE_ACTION[action].label} ${service.name} · ${service.id}`}
                  keywords={["service", service.layer, service.kind]}
                  icon={SERVICE_ACTION[action].icon}
                  onSelect={() => {
                    onService(service, action);
                  }}
                  trailing={<ServiceState service={service} />}
                >
                  <span className="truncate">
                    {SERVICE_ACTION[action].label} {service.name}
                  </span>
                  {service.required && <span className="shrink-0 text-xs text-ink-3">required</span>}
                </Row>
              )),
            )}
          </Command.Group>
        )}

        {commands.data && commands.data.length > 0 && (
          <Command.Group heading={<Heading>Commands</Heading>} className={GROUP}>
            {commands.data.map((spec) => (
              <Row
                key={spec.id}
                value={`${spec.title} · utinix ${specText(spec)}`}
                keywords={[spec.group, "command", "run"]}
                icon={ChevronRight}
                onSelect={() => {
                  onCommand(spec);
                }}
                trailing={
                  <>
                    <CommandMarks spec={spec} />
                    {spec.group}
                  </>
                }
              >
                <span className="truncate">{spec.title}</span>
                <span className="mono shrink-0 text-xs text-ink-3">utinix {specText(spec)}</span>
              </Row>
            ))}
          </Command.Group>
        )}

        {documents.length > 0 && (
          <Command.Group heading={<Heading>Documents</Heading>} className={GROUP}>
            {documents.map((doc) => (
              <Row
                key={doc.path}
                value={`${doc.title} · ${doc.path}`}
                keywords={[doc.kind, "document"]}
                icon={FileText}
                onSelect={() => {
                  onGo(docHref(doc.path));
                }}
                trailing={<span className="max-w-44 truncate">{doc.status ?? doc.kind}</span>}
              >
                <span className="truncate">{doc.title}</span>
              </Row>
            ))}
          </Command.Group>
        )}

        {overview.isPending && <Note>Loading services…</Note>}
        {overview.isError && (
          <Note tone="down">Could not load services: {overview.error.message}</Note>
        )}
        {commands.isPending && <Note>Loading commands…</Note>}
        {commands.isError && (
          <Note tone="down">Could not load commands: {commands.error.message}</Note>
        )}
        {specs.isPending && <Note>Loading documents…</Note>}
        {specs.isError && <Note tone="down">Could not load documents: {specs.error.message}</Note>}
      </Command.List>
      <footer className="flex h-9 items-center gap-4 border-t border-line px-3 text-2xs text-ink-3">
        <FooterKey
          keys={
            <>
              <Kbd>↑</Kbd>
              <Kbd>↓</Kbd>
            </>
          }
        >
          navigate
        </FooterKey>
        <FooterKey keys={<Kbd>↵</Kbd>}>run</FooterKey>
        <FooterKey keys={<Kbd>esc</Kbd>}>close</FooterKey>
      </footer>
    </Command>
  );
}

export function Palette({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const navigate = useNavigate();
  const [argumentFor, setArgumentFor] = useState<CommandSpec | null>(null);
  const [command, setCommand] = useState<CommandRequest | null>(null);
  const [service, setService] = useState<ServiceRequest | null>(null);

  function close() {
    setArgumentFor(null);
    onOpenChange(false);
  }

  /** Run a command now, or ask first when it changes something. */
  function launch(spec: CommandSpec, args: string[]) {
    close();
    if (spec.mutating) setCommand({ title: spec.title, args, slow: spec.slow });
    else void runCommand(args);
  }

  return (
    <>
      <Dialog.Root
        open={open}
        onOpenChange={(next) => {
          if (next) onOpenChange(true);
          else close();
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[2px]" />
          <Dialog.Content
            aria-describedby={undefined}
            onEscapeKeyDown={(event) => {
              // In the argument step, Esc goes back to the list; a second Esc closes.
              if (argumentFor !== null) {
                event.preventDefault();
                setArgumentFor(null);
              }
            }}
            className="fixed top-[14vh] left-1/2 z-50 w-[min(42rem,calc(100vw-2rem))] -translate-x-1/2 animate-in overflow-hidden rounded-lg border border-line bg-raised shadow-pop"
          >
            <Dialog.Title className="sr-only">Command palette</Dialog.Title>
            {argumentFor !== null ? (
              <ArgumentStep
                key={argumentFor.id}
                spec={argumentFor}
                onRun={(args) => {
                  launch(argumentFor, args);
                }}
                onBack={() => {
                  setArgumentFor(null);
                }}
              />
            ) : (
              <Browse
                onGo={(to) => {
                  close();
                  void navigate(to);
                }}
                onService={(target, action) => {
                  close();
                  if (needsConfirm(target, action)) setService({ service: target, action });
                  else void runAction(target, action);
                }}
                onCommand={(spec) => {
                  if (spec.takes !== null) setArgumentFor(spec);
                  else launch(spec, [...spec.args]);
                }}
              />
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>

      <ConfirmCommand
        request={command}
        onClose={() => {
          setCommand(null);
        }}
        onConfirm={(request) => {
          void runCommand(request.args);
        }}
      />
      <ConfirmServiceAction
        request={service}
        onClose={() => {
          setService(null);
        }}
      />
    </>
  );
}
