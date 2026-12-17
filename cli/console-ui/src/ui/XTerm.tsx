// xterm.js as a React component. It fills its container, takes every colour from the theme's CSS
// variables (and follows the theme when it toggles), and is written to through a ref so that
// streamed output never re-renders React.
import { FitAddon } from "@xterm/addon-fit";
import { Terminal, type ITheme } from "@xterm/xterm";
import "@xterm/xterm/css/xterm.css";
import { useEffect, useImperativeHandle, useRef, type Ref } from "react";
import { cn } from "@/ui";

export interface XTermHandle {
  /** Append raw output. ANSI codes are honoured; a bare "\n" starts a new line. */
  write: (data: string) => void;
  /** Drop the screen and the scrollback. Ordered with `write`: earlier writes land first. */
  clear: () => void;
  focus: () => void;
  scrollToBottom: () => void;
}

/** SGR helpers for callers that print their own lines. Only the theme's inks and signals exist. */
export const sgr = {
  dim: (text: string) => `\u001b[90m${text}\u001b[39m`,
  bold: (text: string) => `\u001b[1m${text}\u001b[22m`,
  down: (text: string) => `\u001b[31m${text}\u001b[39m`,
  warn: (text: string) => `\u001b[33m${text}\u001b[39m`,
} as const;

const FONT = '"Geist Mono Variable", ui-monospace, "SF Mono", Menlo, monospace';
const FONT_PROBE = '12px "Geist Mono Variable"';
const HIDE_CURSOR = "\u001b[?25l";
const RESET = "\u001bc";

function token(style: CSSStyleDeclaration, name: string): string {
  return style.getPropertyValue(name).trim();
}

/** The palette is the grey scale: red and yellow are the two signals, every other ANSI colour is
 * an ink. A CLI that prints green for "ok" reads as plain ink; only trouble is coloured. */
function readTheme(surface: "bg" | "surface", readOnly: boolean): ITheme {
  const style = getComputedStyle(document.documentElement);
  const background = token(style, surface === "bg" ? "--bg" : "--surface");
  const ink = token(style, "--ink");
  const ink2 = token(style, "--ink-2");
  const ink3 = token(style, "--ink-3");
  const down = token(style, "--signal-down");
  const warn = token(style, "--signal-warn");
  const lineStrong = token(style, "--line-strong");
  return {
    background,
    foreground: ink,
    cursor: readOnly ? background : ink,
    cursorAccent: background,
    selectionBackground: lineStrong,
    selectionInactiveBackground: token(style, "--line"),
    scrollbarSliderBackground: lineStrong,
    scrollbarSliderHoverBackground: ink3,
    scrollbarSliderActiveBackground: ink3,
    black: ink3,
    red: down,
    green: ink,
    yellow: warn,
    blue: ink2,
    magenta: ink2,
    cyan: ink2,
    white: ink,
    brightBlack: ink3,
    brightRed: down,
    brightGreen: ink,
    brightYellow: warn,
    brightBlue: ink2,
    brightMagenta: ink2,
    brightCyan: ink2,
    brightWhite: ink,
  };
}

export function XTerm({
  ref,
  label,
  readOnly = true,
  surface = "surface",
  scrollback = 10_000,
  onInput,
  className,
}: {
  ref?: Ref<XTermHandle>;
  /** Accessible name of the terminal region, e.g. "Command output". */
  label: string;
  /** Output only: no stdin, no cursor. */
  readOnly?: boolean;
  /** Which theme colour sits behind the text. */
  surface?: "bg" | "surface";
  scrollback?: number;
  /** Keys typed into the terminal, when it is not read-only. */
  onInput?: (data: string) => void;
  className?: string;
}) {
  const host = useRef<HTMLDivElement>(null);
  const term = useRef<Terminal | null>(null);
  // Writes made before the terminal exists (a parent effect can run first) are kept and replayed.
  const early = useRef<string[]>([]);
  const input = useRef(onInput);
  useEffect(() => {
    input.current = onInput;
  }, [onInput]);

  useImperativeHandle(
    ref,
    () => ({
      write: (data) => {
        if (term.current) term.current.write(data);
        else early.current.push(data);
      },
      clear: () => {
        const sequence = readOnly ? RESET + HIDE_CURSOR : RESET;
        if (term.current) term.current.write(sequence);
        else early.current = [];
      },
      focus: () => term.current?.focus(),
      scrollToBottom: () => term.current?.scrollToBottom(),
    }),
    [readOnly],
  );

  useEffect(() => {
    const element = host.current;
    if (!element) return;
    const terminal = new Terminal({
      convertEol: true,
      cursorBlink: !readOnly,
      cursorStyle: "bar",
      cursorInactiveStyle: "none",
      disableStdin: readOnly,
      drawBoldTextInBrightColors: false,
      fontFamily: FONT,
      fontSize: 12,
      fontWeight: "400",
      fontWeightBold: "600",
      lineHeight: 1.45,
      scrollback,
      theme: readTheme(surface, readOnly),
    });
    const sizer = new FitAddon();
    terminal.loadAddon(sizer);
    terminal.open(element);
    if (readOnly) terminal.write(HIDE_CURSOR);
    for (const data of early.current) terminal.write(data);
    early.current = [];
    term.current = terminal;

    const typed = terminal.onData((data) => input.current?.(data));

    // Size the grid to the container: the addon proposes columns and rows from the cell size.
    let frame = 0;
    const resizeToContainer = () => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        if (element.clientWidth === 0 || element.clientHeight === 0) return;
        const size = sizer.proposeDimensions();
        if (!size || Number.isNaN(size.cols) || Number.isNaN(size.rows)) return;
        if (size.cols !== terminal.cols || size.rows !== terminal.rows) {
          terminal.resize(size.cols, size.rows);
        }
      });
    };
    resizeToContainer();
    const resize = new ResizeObserver(resizeToContainer);
    resize.observe(element);

    // xterm measures a cell once, when it opens. If Geist Mono arrives later the grid would stay
    // sized for the fallback font, so measure again when the font is ready.
    let alive = true;
    if (!document.fonts.check(FONT_PROBE)) {
      void document.fonts.load(FONT_PROBE).then(() => {
        if (!alive) return;
        terminal.options.fontFamily = "monospace";
        terminal.options.fontFamily = FONT;
        resizeToContainer();
      });
    }

    const themed = new MutationObserver(() => {
      terminal.options.theme = readTheme(surface, readOnly);
    });
    themed.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

    return () => {
      alive = false;
      cancelAnimationFrame(frame);
      themed.disconnect();
      resize.disconnect();
      typed.dispose();
      term.current = null;
      terminal.dispose();
    };
  }, [readOnly, scrollback, surface]);

  return (
    <div
      role="region"
      aria-label={label}
      className={cn(
        "h-full min-h-0 w-full overflow-hidden",
        surface === "bg" ? "bg-bg" : "bg-surface",
        className,
      )}
    >
      <div ref={host} className="h-full w-full" />
    </div>
  );
}
