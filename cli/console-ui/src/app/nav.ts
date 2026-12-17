import {
  BookOpenText,
  Boxes,
  Cpu,
  Database,
  LayoutDashboard,
  Route,
  ScrollText,
  Server,
  SquareTerminal,
  type LucideIcon,
} from "lucide-react";

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Shown in the command palette and as the page's one-line purpose. */
  hint: string;
  group: "Observe" | "Control" | "Understand";
  keys: string; // "g o": press g then o
}

export const NAV: readonly NavItem[] = [
  { to: "/", label: "Overview", icon: LayoutDashboard, hint: "The 12 layers on the path a question takes", group: "Observe", keys: "g o" },
  { to: "/layers", label: "Layers", icon: Boxes, hint: "Owner, state, functions and spec of each layer", group: "Observe", keys: "g l" },
  { to: "/services", label: "Services", icon: Server, hint: "Everything that runs: start, stop, pause, restart", group: "Control", keys: "g s" },
  { to: "/models", label: "Models", icon: Cpu, hint: "Forge model servers, memory budget, speed tests", group: "Control", keys: "g m" },
  { to: "/terminal", label: "Terminal", icon: SquareTerminal, hint: "Every utinix command, with live output", group: "Control", keys: "g t" },
  { to: "/logs", label: "Logs", icon: ScrollText, hint: "Tail any service log", group: "Observe", keys: "g g" },
  { to: "/trace", label: "Trace", icon: Route, hint: "Ask one question and watch each layer's step", group: "Observe", keys: "g r" },
  { to: "/data", label: "Data", icon: Database, hint: "Synthetic sources, live feed, documents, identity", group: "Observe", keys: "g d" },
  { to: "/specs", label: "Specs", icon: BookOpenText, hint: "Invariants, decisions, contracts and runbooks", group: "Understand", keys: "g p" },
];
