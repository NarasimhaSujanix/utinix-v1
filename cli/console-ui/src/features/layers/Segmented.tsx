// A row of mutually exclusive choices, for filtering a view. Each choice is a toggle button,
// so it works with Tab and Space and says which one is pressed.
import { cn } from "@/ui";

export function Segmented<T extends string>({
  label,
  value,
  onChange,
  options,
}: {
  /** What is being chosen, for screen readers: "Filter layers". */
  label: string;
  value: T;
  onChange: (value: T) => void;
  options: readonly { id: T; label: string; count?: number }[];
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className="inline-flex gap-0.5 rounded-md border border-line bg-surface p-0.5"
    >
      {options.map((option) => {
        const selected = option.id === value;
        return (
          <button
            key={option.id}
            type="button"
            aria-pressed={selected}
            onClick={() => {
              onChange(option.id);
            }}
            className={cn(
              "flex h-6 items-center gap-1.5 rounded-sm px-2 text-xs font-medium whitespace-nowrap transition-colors",
              selected ? "bg-hover text-ink" : "text-ink-2 hover:text-ink",
            )}
          >
            {option.label}
            {option.count !== undefined && (
              <span className={cn("tnum font-normal", selected ? "text-ink-2" : "text-ink-3")}>
                {option.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
