// The frame every page sits in: a rail on the left, a bar on top, the dock at the bottom.
import { Command, GitBranch, Moon, PanelBottom, Sun } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { Toaster } from "sonner";
import { useOverview } from "@/api/hooks";
import { gib } from "@/lib/format";
import { jobs, useJobStore } from "@/lib/jobs";
import { useTheme } from "@/lib/theme";
import { cn, IconButton, Kbd, Meter, StatusDot, Tooltip } from "@/ui";
import { Dock } from "./Dock";
import { NAV } from "./nav";
import { PageBoundary } from "./PageBoundary";
import { Palette } from "./Palette";

function Wordmark() {
  return (
    <div className="flex h-12 items-center gap-2.5 px-4">
      <span className="inline-flex size-6 items-center justify-center rounded-md bg-invert text-invert-ink">
        <svg viewBox="0 0 16 16" className="size-3.5" aria-hidden>
          <path d="M4 3v5a4 4 0 0 0 8 0V3" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
      </span>
      <span className="text-sm font-semibold tracking-tight">Utinix</span>
      <span className="text-sm text-ink-3">Console</span>
    </div>
  );
}

function Rail() {
  const groups = ["Observe", "Control", "Understand"] as const;
  return (
    <nav aria-label="Sections" className="flex-1 overflow-y-auto px-2 py-2">
      {groups.map((group) => (
        <div key={group} className="pb-3">
          <div className="eyebrow px-2 pb-1">{group}</div>
          {NAV.filter((item) => item.group === group).map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === "/"}
              className={({ isActive }) =>
                cn(
                  "group flex h-8 items-center gap-2.5 rounded-md px-2 text-sm transition-colors",
                  isActive ? "bg-hover text-ink" : "text-ink-2 hover:bg-hover hover:text-ink",
                )
              }
            >
              <item.icon className="size-4 shrink-0" strokeWidth={1.75} aria-hidden />
              <span className="flex-1 truncate">{item.label}</span>
            </NavLink>
          ))}
        </div>
      ))}
    </nav>
  );
}

/** The machine at a glance: memory against the 30 GiB floor, and where the code stands. */
function HostCard() {
  const { data } = useOverview();
  if (!data) return <div className="h-24 border-t border-line" />;
  const { memory } = data.host;
  const used = memory.total_gib - memory.available_gib;
  const low = memory.available_gib < memory.floor_gib;
  return (
    <div className="space-y-2.5 border-t border-line px-4 py-3">
      <div>
        <div className="flex items-baseline justify-between pb-1.5 text-xs">
          <span className="text-ink-3">Memory free</span>
          <span className={cn("tnum font-medium", low ? "text-down" : "text-ink")}>
            {gib(memory.available_gib)} <span className="font-normal text-ink-3">GiB</span>
          </span>
        </div>
        <Tooltip label={`${gib(used)} of ${gib(memory.total_gib)} GiB used. The mark is the ${memory.floor_gib} GiB floor that must stay free.`}>
          <div className="py-1">
            <Meter
              label="Memory used"
              value={used}
              max={memory.total_gib}
              marker={memory.total_gib - memory.floor_gib}
              {...(low ? { tone: "down" as const } : {})}
            />
          </div>
        </Tooltip>
      </div>
      <div className="flex items-center gap-1.5 text-xs text-ink-3">
        <GitBranch className="size-3.5 shrink-0" strokeWidth={1.75} aria-hidden />
        <span className="mono truncate text-ink-2">{data.git.branch}</span>
        {data.git.ahead > 0 && <span className="tnum">+{data.git.ahead}</span>}
        {data.git.dirty > 0 && <span className="tnum text-warn">~{data.git.dirty}</span>}
      </div>
      <div className="truncate text-xs text-ink-3">{data.host.name}</div>
    </div>
  );
}

/** One line that answers "is it all right?". */
function Health() {
  const { data, isError } = useOverview();
  if (isError) {
    return (
      <span className="flex items-center gap-2 text-sm text-down">
        <StatusDot tone="down" /> Console API not answering
      </span>
    );
  }
  if (!data) return <span className="text-sm text-ink-3">Checking…</span>;
  const required = data.services.filter((service) => service.required);
  const down = required.filter((service) => service.state !== "up");
  const paused = data.services.filter((service) => service.state === "paused").length;
  if (down.length > 0) {
    return (
      <span className="flex items-center gap-2 text-sm">
        <StatusDot tone="down" pulse />
        <span className="font-medium text-down">{down.length} required down</span>
        <span className="truncate text-ink-3">{down.map((service) => service.name).join(", ")}</span>
      </span>
    );
  }
  return (
    <span className="flex items-center gap-2 text-sm">
      <StatusDot tone={paused > 0 ? "warn" : "up"} />
      <span className="font-medium">Answer path up</span>
      <span className="tnum text-ink-3">
        {required.length}/{required.length} required
        {paused > 0 && ` · ${paused} paused`}
      </span>
    </span>
  );
}

/** `g` then a letter jumps to a page; ⌘K opens the palette; ⌃` toggles the dock. */
function useShortcuts(openPalette: () => void) {
  const navigate = useNavigate();
  const pendingG = useRef(0);
  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      const typing =
        target !== null &&
        (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable ||
          target.closest(".xterm") !== null);
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        openPalette();
        return;
      }
      if (event.ctrlKey && event.key === "`") {
        event.preventDefault();
        jobs.toggleDock();
        return;
      }
      if (typing || event.metaKey || event.ctrlKey || event.altKey) return;
      if (event.key === "g") {
        pendingG.current = Date.now();
        return;
      }
      if (Date.now() - pendingG.current < 900) {
        const item = NAV.find((entry) => entry.keys === `g ${event.key}`);
        pendingG.current = 0;
        if (item) {
          event.preventDefault();
          void navigate(item.to);
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [navigate, openPalette]);
}

export function Shell() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [theme, toggleTheme] = useTheme();
  const { dockOpen, jobs: liveJobs } = useJobStore();
  const running = liveJobs.filter((job) => job.state === "running").length;
  const location = useLocation();
  const main = useRef<HTMLElement>(null);
  useShortcuts(() => {
    setPaletteOpen(true);
  });
  useEffect(() => {
    main.current?.scrollTo({ top: 0 });
  }, [location.pathname]);

  return (
    <div className="flex h-full">
      <aside className="flex w-56 shrink-0 flex-col border-r border-line bg-bg">
        <Wordmark />
        <Rail />
        <HostCard />
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line px-5">
          <div className="min-w-0 flex-1">
            <Health />
          </div>
          <button
            type="button"
            onClick={() => {
              setPaletteOpen(true);
            }}
            className="flex h-8 w-64 items-center gap-2 rounded-md border border-line bg-surface px-2.5 text-sm text-ink-3 transition-colors hover:border-line-strong hover:text-ink-2"
          >
            <Command className="size-3.5" strokeWidth={1.75} aria-hidden />
            <span className="flex-1 text-left">Run a command or jump…</span>
            <Kbd>⌘K</Kbd>
          </button>
          <IconButton
            icon={PanelBottom}
            label={`${dockOpen ? "Hide" : "Show"} command output (Ctrl \`)`}
            onClick={jobs.toggleDock}
            className={cn(running > 0 && "text-ink")}
            busy={running > 0 && !dockOpen}
          />
          <IconButton
            icon={theme === "dark" ? Sun : Moon}
            label={theme === "dark" ? "Light theme" : "Dark theme"}
            onClick={toggleTheme}
          />
        </header>
        <main ref={main} className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[1400px] px-6 py-6">
            <PageBoundary resetKey={location.pathname}>
              <Outlet />
            </PageBoundary>
          </div>
        </main>
        <Dock />
      </div>
      <Palette open={paletteOpen} onOpenChange={setPaletteOpen} />
      <Toaster
        position="bottom-right"
        theme={theme}
        toastOptions={{
          style: {
            background: "var(--raised)",
            color: "var(--ink)",
            border: "1px solid var(--line)",
            fontFamily: "var(--font-sans)",
            fontSize: "0.8125rem",
          },
        }}
      />
    </div>
  );
}
