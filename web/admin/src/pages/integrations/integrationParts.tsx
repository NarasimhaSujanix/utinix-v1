// Shared bits for the Integrations pages: connector initials and the "what it can do" chips.
import Box from "@mui/material/Box";
import type { ConnectorKind } from "../../api/types/integrations";
import { StatusChip } from "../../components";

const KIND_TONE: Record<ConnectorKind, "pri" | "sec" | "ok" | "warn" | "mut"> = {
  "Sign-in": "mut", Search: "pri", Lookup: "sec", Actions: "warn", Channel: "ok", Notify: "ok", Export: "mut",
};

export const ALL_KINDS: ConnectorKind[] = ["Sign-in", "Search", "Lookup", "Actions", "Channel", "Notify", "Export"];

export function Kinds({ kinds }: { kinds: ConnectorKind[] }) {
  return <Box sx={{ display: "flex", gap: 0.5, flexWrap: "wrap" }}>{kinds.map((k) => <StatusChip key={k} label={k} tone={KIND_TONE[k]} />)}</Box>;
}

export function Initials({ name, size = 30 }: { name: string; size?: number }) {
  const text = name.replace(/[^A-Za-z ]/g, "").split(/\s+/).filter(Boolean).map((w) => w[0]).join("").slice(0, 2).toUpperCase() || "C";
  return <Box aria-hidden sx={{ width: size, height: size, flex: "none", borderRadius: 1.5, bgcolor: "action.selected", display: "grid", placeItems: "center", fontSize: size * 0.4, fontWeight: 700 }}>{text}</Box>;
}
