// Small form controls the control pages share: a filter box, a segmented choice, a pressed/unpressed
// toggle and an icon that is a link. Built from the same tokens as src/ui.
import { Search, X, type LucideIcon } from "lucide-react";
import type { ReactNode, Ref } from "react";
import { cn, Tooltip } from "@/ui";

export function FilterInput({
  value,
  onChange,
  label,
  placeholder,
  className,
  ref,
}: {
  value: string;
  onChange: (value: string) => void;
  /** Accessible name; also the placeholder unless one is given. */
  label: string;
  placeholder?: string;
  className?: string;
  ref?: Ref<HTMLInputElement>;
}) {
  return (
    <div
      className={cn(
        "flex h-8 items-center gap-2 rounded-md border border-line bg-surface px-2.5 transition-colors",
        "focus-within:border-line-strong",
        className,
      )}
    >
      <Search className="size-3.5 shrink-0 text-ink-3" strokeWidth={1.75} aria-hidden />
      <input
        ref={ref}
        type="text"
        value={value}
        aria-label={label}
        placeholder={placeholder ?? label}
        spellCheck={false}
        autoComplete="off"
        onChange={(event) => {
          onChange(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape" && value !== "") {
            event.stopPropagation();
            onChange("");
          }
        }}
        className="min-w-0 flex-1 bg-transparent text-sm text-ink outline-none placeholder:text-ink-3"
      />
      {value !== "" && (
        <button
          type="button"
          aria-label="Clear the filter"
          onClick={() => {
            onChange("");
          }}
          className="-mr-1 inline-flex size-5 items-center justify-center rounded-sm text-ink-3 hover:text-ink"
        >
          <X className="size-3.5" strokeWidth={1.75} aria-hidden />
        </button>
      )}
    </div>
  );
}

/** One choice out of a few, as a row of joined buttons. */
export function Segmented<T extends string>({
  value,
  onChange,
  options,
  label,
}: {
  value: T;
  onChange: (value: T) => void;
  options: readonly { id: T; label: ReactNode; count?: number }[];
  label: string;
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className="inline-flex h-8 shrink-0 items-center rounded-md border border-line bg-surface p-0.5"
      onKeyDown={(event) => {
        if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
        const index = options.findIndex((option) => option.id === value);
        const step = event.key === "ArrowRight" ? 1 : -1;
        const next = options[(index + step + options.length) % options.length];
        if (!next) return;
        event.preventDefault();
        onChange(next.id);
        const buttons = event.currentTarget.querySelectorAll<HTMLButtonElement>("button");
        buttons[(index + step + options.length) % options.length]?.focus();
      }}
    >
      {options.map((option) => {
        const selected = option.id === value;
        return (
          <button
            key={option.id}
            type="button"
            role="radio"
            aria-checked={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => {
              onChange(option.id);
            }}
            className={cn(
              "inline-flex h-full items-center gap-1.5 rounded-sm px-2.5 text-xs font-medium whitespace-nowrap transition-colors",
              selected ? "bg-hover text-ink" : "text-ink-3 hover:text-ink",
            )}
          >
            {option.label}
            {option.count !== undefined && (
              <span className={cn("tnum font-normal", selected ? "text-ink-2" : "text-ink-4")}>
                {option.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

/** A setting that is on or off, shown as a button that stays pressed. */
export function Toggle({
  pressed,
  onChange,
  icon: Icon,
  children,
  busy = false,
}: {
  pressed: boolean;
  onChange: (pressed: boolean) => void;
  icon?: LucideIcon;
  children: ReactNode;
  /** Pulses the icon: something is streaming. */
  busy?: boolean;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={() => {
        onChange(!pressed);
      }}
      className={cn(
        "inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md border px-2.5 text-xs font-medium whitespace-nowrap transition-colors",
        pressed
          ? "border-line-strong bg-hover text-ink"
          : "border-line bg-surface text-ink-2 hover:bg-hover hover:text-ink",
      )}
    >
      {Icon && (
        <Icon
          className={cn("size-3.5", busy && "animate-pulse-slow")}
          strokeWidth={1.75}
          aria-hidden
        />
      )}
      {children}
    </button>
  );
}

/** The link twin of IconButton: same box, but it navigates. */
export function IconLink({
  icon: Icon,
  label,
  href,
  className,
}: {
  icon: LucideIcon;
  label: string;
  href: string;
  className?: string;
}) {
  return (
    <Tooltip label={label}>
      <a
        href={href}
        target="_blank"
        rel="noreferrer"
        aria-label={label}
        className={cn(
          "inline-flex size-7 shrink-0 items-center justify-center rounded-md text-ink-2 transition-colors hover:bg-hover hover:text-ink",
          className,
        )}
      >
        <Icon className="size-4" strokeWidth={1.75} aria-hidden />
      </a>
    </Tooltip>
  );
}
