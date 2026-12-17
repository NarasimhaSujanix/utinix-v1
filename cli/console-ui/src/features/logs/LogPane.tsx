// The scrolling body of a log: mono lines, level words marked, filter matches highlighted. It
// stays at the newest line until the reader scrolls up, and offers a way back down.
import { ArrowDown } from "lucide-react";
import { memo, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { Button, cn } from "@/ui";
import { segments, type LogLine } from "./lines";

const NEAR_BOTTOM = 40; // px: closer than this counts as "at the newest line"

/** One line. Off-screen lines are skipped by the browser (content-visibility), so a few thousand
 * rows scroll as smoothly as a few dozen. */
const LogRow = memo(function LogRow({
  text,
  needle,
  wrap,
}: {
  text: string;
  needle: string;
  wrap: boolean;
}) {
  return (
    <div
      className={cn(
        "min-h-[1.125rem] px-3 [contain-intrinsic-size:auto_1.125rem] [content-visibility:auto] hover:bg-hover",
        wrap ? "break-all whitespace-pre-wrap" : "whitespace-pre",
      )}
    >
      {segments(text, needle).map((segment, index) =>
        segment.kind === "plain" ? (
          segment.text
        ) : segment.kind === "match" ? (
          <mark key={index} className="rounded-sm bg-invert text-invert-ink">
            {segment.text}
          </mark>
        ) : (
          <span
            key={index}
            className={cn("font-medium", segment.kind === "down" ? "text-down" : "text-warn")}
          >
            {segment.text}
          </span>
        ),
      )}
    </div>
  );
});

export function LogPane({
  rows,
  needle = "",
  wrap = false,
  label,
  empty,
  className,
}: {
  rows: readonly LogLine[];
  needle?: string;
  wrap?: boolean;
  /** Accessible name: which log this is. */
  label: string;
  /** Shown instead of lines when there are none. */
  empty: ReactNode;
  className?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const [away, setAway] = useState(false);

  function toBottom() {
    const element = box.current;
    if (element) element.scrollTop = element.scrollHeight;
  }

  // New lines keep the view at the bottom, unless the reader has scrolled up to read.
  useLayoutEffect(() => {
    if (!stick.current) return;
    toBottom();
    // Rows that have just come on screen get their real height a frame later.
    const frame = requestAnimationFrame(() => {
      if (stick.current) toBottom();
    });
    return () => {
      cancelAnimationFrame(frame);
    };
  }, [rows, wrap]);

  return (
    <div className={cn("relative min-h-0 flex-1", className)}>
      <div
        ref={box}
        role="log"
        aria-label={label}
        aria-live="off"
        tabIndex={0}
        onScroll={(event) => {
          const element = event.currentTarget;
          const near =
            element.scrollHeight - element.scrollTop - element.clientHeight < NEAR_BOTTOM;
          stick.current = near;
          setAway(!near);
        }}
        className="mono h-full overflow-auto text-xs text-ink-2 focus-visible:outline-offset-[-2px]"
      >
        {rows.length === 0 ? (
          <div className="flex h-full items-center justify-center font-sans">{empty}</div>
        ) : (
          <div className={cn("py-2", !wrap && "w-max min-w-full")}>
            {rows.map((row) => (
              <LogRow key={row.key} text={row.text} needle={needle} wrap={wrap} />
            ))}
          </div>
        )}
      </div>
      {away && rows.length > 0 && (
        <Button
          size="sm"
          icon={ArrowDown}
          onClick={() => {
            stick.current = true;
            setAway(false);
            toBottom();
          }}
          className="absolute right-4 bottom-3 animate-in shadow-pop"
        >
          Latest
        </Button>
      )}
    </div>
  );
}
