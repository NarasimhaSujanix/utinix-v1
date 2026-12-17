// The console's component set. Pages compose these and add no colours, radii or font sizes of
// their own: if something is missing, add it here.
import { clsx, type ClassValue } from "clsx";
import { LoaderCircle, type LucideIcon } from "lucide-react";
import { Dialog as RDialog, Tabs as RTabs, Tooltip as RTooltip } from "radix-ui";
import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode, TdHTMLAttributes } from "react";

export function cn(...inputs: ClassValue[]): string {
  return clsx(inputs);
}

// ───────────────────────────────────────────────────────────── status

export type Tone = "up" | "down" | "warn" | "idle" | "off";

const TONE_LABEL: Record<Tone, string> = {
  up: "Up",
  down: "Down",
  warn: "Attention",
  idle: "Idle",
  off: "Not built",
};

/** State as shape first, colour second: a filled dot is up, a ring is not running, and only
 * trouble gets a colour. Readable without colour vision. */
export function StatusDot({
  tone,
  pulse = false,
  className,
}: {
  tone: Tone;
  pulse?: boolean;
  className?: string;
}) {
  return (
    <span
      role="img"
      aria-label={TONE_LABEL[tone]}
      className={cn(
        "inline-block size-2 shrink-0 rounded-full",
        tone === "up" && "bg-ink",
        tone === "down" && "bg-down",
        tone === "warn" && "bg-warn",
        tone === "idle" && "border border-ink-3",
        tone === "off" && "border border-dashed border-ink-4",
        pulse && "animate-pulse-slow",
        className,
      )}
    />
  );
}

export function Badge({
  children,
  tone = "neutral",
  className,
}: {
  children: ReactNode;
  tone?: "neutral" | "solid" | "down" | "warn" | "ghost";
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-sm px-1.5 text-2xs font-medium whitespace-nowrap",
        tone === "neutral" && "border border-line text-ink-2",
        tone === "solid" && "bg-invert text-invert-ink",
        tone === "down" && "border border-down/40 text-down",
        tone === "warn" && "border border-warn/40 text-warn",
        tone === "ghost" && "text-ink-3",
        className,
      )}
    >
      {children}
    </span>
  );
}

// ───────────────────────────────────────────────────────────── buttons

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger";
  size?: "sm" | "md";
  icon?: LucideIcon;
  busy?: boolean;
};

export function Button({
  variant = "secondary",
  size = "md",
  icon: Icon,
  busy = false,
  className,
  children,
  disabled,
  ...rest
}: ButtonProps) {
  return (
    <button
      type="button"
      disabled={disabled === true || busy}
      className={cn(
        "inline-flex shrink-0 items-center justify-center gap-1.5 rounded-md font-medium whitespace-nowrap transition-colors",
        "disabled:opacity-40",
        size === "sm" ? "h-6 px-2 text-xs" : "h-8 px-3 text-sm",
        variant === "primary" && "bg-invert text-invert-ink hover:opacity-90",
        variant === "secondary" && "border border-line bg-surface text-ink hover:bg-hover",
        variant === "ghost" && "text-ink-2 hover:bg-hover hover:text-ink",
        variant === "danger" && "border border-down/40 text-down hover:bg-down/10",
        className,
      )}
      {...rest}
    >
      {busy ? (
        <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
      ) : (
        Icon && <Icon className="size-3.5" aria-hidden strokeWidth={1.75} />
      )}
      {children}
    </button>
  );
}

/** A square icon button. `label` is required: it is the accessible name and the tooltip. */
export function IconButton({
  icon: Icon,
  label,
  className,
  busy = false,
  disabled,
  ...rest
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
  icon: LucideIcon;
  label: string;
  busy?: boolean;
}) {
  return (
    <Tooltip label={label}>
      <button
        type="button"
        aria-label={label}
        disabled={disabled === true || busy}
        className={cn(
          "inline-flex size-7 shrink-0 items-center justify-center rounded-md text-ink-2 transition-colors",
          "hover:bg-hover hover:text-ink disabled:opacity-30",
          className,
        )}
        {...rest}
      >
        {busy ? (
          <LoaderCircle className="size-3.5 animate-spin" aria-hidden />
        ) : (
          <Icon className="size-4" aria-hidden strokeWidth={1.75} />
        )}
      </button>
    </Tooltip>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-flex h-5 min-w-5 items-center justify-center rounded-sm border border-line bg-surface px-1 text-2xs text-ink-2">
      {children}
    </kbd>
  );
}

// ───────────────────────────────────────────────────────────── surfaces

export function Panel({
  title,
  hint,
  actions,
  children,
  className,
  flush = false,
}: {
  title?: ReactNode;
  hint?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
  /** No inner padding: for tables and lists that run edge to edge. */
  flush?: boolean;
}) {
  return (
    <section className={cn("rounded-lg border border-line bg-surface", className)}>
      {(title !== undefined || actions !== undefined) && (
        <header className="flex min-h-10 items-center gap-3 border-b border-line px-4 py-2">
          <div className="min-w-0 flex-1">
            {title !== undefined && <h2 className="text-sm font-medium text-ink">{title}</h2>}
            {hint !== undefined && <p className="text-xs text-ink-3">{hint}</p>}
          </div>
          {actions}
        </header>
      )}
      <div className={flush ? "" : "p-4"}>{children}</div>
    </section>
  );
}

export function PageHeader({
  title,
  subtitle,
  actions,
  eyebrow,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end gap-4 pb-5">
      <div className="min-w-0 flex-1">
        {eyebrow !== undefined && <div className="eyebrow pb-1">{eyebrow}</div>}
        <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle !== undefined && <p className="max-w-3xl pt-1 text-sm text-ink-2">{subtitle}</p>}
      </div>
      {actions !== undefined && <div className="flex items-center gap-2">{actions}</div>}
    </header>
  );
}

/** A label over a number: the unit of every summary row. */
export function Stat({
  label,
  value,
  unit,
  hint,
  tone,
}: {
  label: string;
  value: ReactNode;
  unit?: string;
  hint?: ReactNode;
  tone?: "down" | "warn";
}) {
  return (
    <div className="min-w-0">
      <div className="eyebrow">{label}</div>
      <div
        className={cn(
          "tnum pt-1 text-2xl font-semibold tracking-tight",
          tone === "down" ? "text-down" : tone === "warn" ? "text-warn" : "text-ink",
        )}
      >
        {value}
        {unit !== undefined && <span className="pl-1 text-sm font-normal text-ink-3">{unit}</span>}
      </div>
      {hint !== undefined && <div className="truncate text-xs text-ink-3">{hint}</div>}
    </div>
  );
}

/** A thin bar for a quantity against a limit, with an optional marker (the memory floor). */
export function Meter({
  value,
  max,
  marker,
  tone,
  label,
}: {
  value: number;
  max: number;
  marker?: number;
  tone?: "down" | "warn";
  label: string;
}) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuenow={Math.round(value)}
      aria-valuemin={0}
      aria-valuemax={Math.round(max)}
      className="relative h-1 w-full rounded-full bg-line"
    >
      <div
        className={cn(
          "h-full rounded-full",
          tone === "down" ? "bg-down" : tone === "warn" ? "bg-warn" : "bg-ink",
        )}
        style={{ width: `${pct}%` }}
      />
      {marker !== undefined && max > 0 && (
        <div
          className="absolute -top-0.5 h-2 w-px bg-ink-2"
          style={{ left: `${Math.min(100, (marker / max) * 100)}%` }}
        />
      )}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse-slow rounded-md bg-hover", className)} aria-hidden />;
}

export function Empty({
  icon: Icon,
  title,
  children,
}: {
  icon?: LucideIcon;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-2 px-6 py-12 text-center">
      {Icon && <Icon className="size-5 text-ink-3" strokeWidth={1.5} aria-hidden />}
      <div className="text-sm font-medium text-ink">{title}</div>
      {children !== undefined && <div className="max-w-md text-sm text-ink-2">{children}</div>}
    </div>
  );
}

/** Shown when a request fails: says what failed and how to look further. */
export function ErrorNote({ error, what }: { error: unknown; what: string }) {
  const message = error instanceof Error ? error.message : String(error);
  return (
    <div role="alert" className="rounded-md border border-down/40 px-3 py-2 text-sm text-down">
      Could not load {what}: {message}
    </div>
  );
}

// ───────────────────────────────────────────────────────────── table

export function Table({ children, className }: HTMLAttributes<HTMLTableElement>) {
  return (
    <div className="overflow-x-auto">
      <table className={cn("w-full border-collapse text-left text-sm", className)}>{children}</table>
    </div>
  );
}

export function Th({ children, className, ...rest }: TdHTMLAttributes<HTMLTableCellElement>) {
  return (
    <th
      scope="col"
      className={cn("eyebrow h-8 border-b border-line px-4 font-medium whitespace-nowrap", className)}
      {...rest}
    >
      {children}
    </th>
  );
}

export function Td({ children, className, ...rest }: TdHTMLAttributes<HTMLTableCellElement>) {
  return (
    <td className={cn("h-10 border-b border-line px-4 align-middle", className)} {...rest}>
      {children}
    </td>
  );
}

/** Add to a <tr> for the hover highlight; rows are never zebra-striped. */
export const rowClass = "transition-colors hover:bg-hover [&:last-child>td]:border-b-0";

// ───────────────────────────────────────────────────────────── overlays

export function Tooltip({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <RTooltip.Root>
      <RTooltip.Trigger asChild>{children}</RTooltip.Trigger>
      <RTooltip.Portal>
        <RTooltip.Content
          sideOffset={6}
          className="z-50 max-w-xs animate-in rounded-md bg-invert px-2 py-1 text-xs text-invert-ink shadow-pop"
        >
          {label}
        </RTooltip.Content>
      </RTooltip.Portal>
    </RTooltip.Root>
  );
}

export function Tabs({
  value,
  onChange,
  tabs,
  children,
}: {
  value: string;
  onChange: (value: string) => void;
  tabs: { id: string; label: ReactNode; count?: number }[];
  children: ReactNode;
}) {
  return (
    <RTabs.Root value={value} onValueChange={onChange}>
      <RTabs.List className="flex gap-5 border-b border-line">
        {tabs.map((tab) => (
          <RTabs.Trigger
            key={tab.id}
            value={tab.id}
            className={cn(
              "-mb-px flex h-9 items-center gap-1.5 border-b text-sm text-ink-2 transition-colors",
              "border-transparent hover:text-ink data-[state=active]:border-ink data-[state=active]:text-ink",
            )}
          >
            {tab.label}
            {tab.count !== undefined && <span className="tnum text-xs text-ink-3">{tab.count}</span>}
          </RTabs.Trigger>
        ))}
      </RTabs.List>
      {children}
    </RTabs.Root>
  );
}

export const TabPanel = RTabs.Content;

/** Ask before anything that stops, restarts or rebuilds. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  children,
  confirmLabel,
  onConfirm,
  danger = false,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: ReactNode;
  confirmLabel: string;
  onConfirm: () => void;
  danger?: boolean;
}) {
  return (
    <RDialog.Root open={open} onOpenChange={onOpenChange}>
      <RDialog.Portal>
        <RDialog.Overlay className="fixed inset-0 z-40 bg-black/50 backdrop-blur-[2px]" />
        <RDialog.Content className="fixed top-1/3 left-1/2 z-50 w-[min(26rem,calc(100vw-2rem))] -translate-x-1/2 animate-in rounded-lg border border-line bg-raised p-5 shadow-pop">
          <RDialog.Title className="text-base font-semibold text-ink">{title}</RDialog.Title>
          <RDialog.Description asChild>
            <div className="pt-2 text-sm text-ink-2">{children}</div>
          </RDialog.Description>
          <div className="flex justify-end gap-2 pt-5">
            <RDialog.Close asChild>
              <Button variant="ghost">Cancel</Button>
            </RDialog.Close>
            <Button
              variant={danger ? "danger" : "primary"}
              onClick={() => {
                onConfirm();
                onOpenChange(false);
              }}
            >
              {confirmLabel}
            </Button>
          </div>
        </RDialog.Content>
      </RDialog.Portal>
    </RDialog.Root>
  );
}

// ───────────────────────────────────────────────────────────── text

/** A command, path or identifier, set in mono. */
export function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cn("mono text-xs text-ink-2", className)}>{children}</span>;
}

/** A person, as initials in a ring plus the name. */
export function Owner({ name, compact = false }: { name: string; compact?: boolean }) {
  const initials = name
    .split(/\s+/)
    .map((part) => part[0] ?? "")
    .join("")
    .slice(0, 2)
    .toUpperCase();
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <span
        aria-hidden
        className="inline-flex size-5 items-center justify-center rounded-full border border-line-strong text-[0.5625rem] font-medium text-ink-2"
      >
        {initials}
      </span>
      {!compact && <span className="text-ink-2">{name}</span>}
    </span>
  );
}
