// Every endpoint the console calls, by backend layer, with the pages that use it.
// The same list, with full request and response shapes, is written to docs/api by `pnpm docs:api`.
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";
import type { EndpointMeta } from "../api/endpoint";
import { endpoints } from "../api/registry";
import { NavLink, PageHeader, Panel, Section } from "../components";

const methodColour: Record<string, "success" | "warning" | "info" | "error"> = { GET: "success", POST: "warning", PATCH: "info", PUT: "info", DELETE: "error" };

function EndpointRow({ ep }: { ep: EndpointMeta }) {
  return (
    <Box sx={{ py: 1.25, borderBottom: 1, borderColor: "divider" }}>
      <Stack direction="row" spacing={1} sx={{ alignItems: "center", flexWrap: "wrap" }}>
        <Chip size="small" label={ep.method} color={methodColour[ep.method] ?? "info"} sx={{ minWidth: 64 }} />
        <Box component="code" sx={{ fontFamily: "ui-monospace, monospace", fontSize: 13 }}>{ep.path}</Box>
        <Typography variant="caption" color="text.secondary">{ep.id}</Typography>
      </Stack>
      <Typography variant="body2" sx={{ mt: 0.5 }}>{ep.summary}</Typography>
      <Typography variant="caption" color="text.secondary" component="div">
        Response <code>{ep.response}</code>
        {ep.request ? <> · Request <code>{ep.request}</code></> : null}
        {ep.mock ? <> · Mock <code>src/mocks/{ep.mock}</code></> : null}
        {ep.usedBy.length ? <> · Used by {ep.usedBy.map((r) => <span key={r}> <NavLink to={r.replace(/:id/, "")}>{r}</NavLink></span>)}</> : null}
      </Typography>
    </Box>
  );
}

export default function ApiCataloguePage() {
  const [layer, setLayer] = useState("All layers");
  const [q, setQ] = useState("");
  const layers = useMemo(() => [...new Set(endpoints.map((e) => e.layer))].sort(), []);
  const shown = endpoints.filter((e) => (layer === "All layers" || e.layer === layer) && (!q || `${e.id} ${e.path} ${e.summary}`.toLowerCase().includes(q.toLowerCase())));
  const byLayer = layers.map((l) => [l, shown.filter((e) => e.layer === l)] as const).filter(([, list]) => list.length);
  return (
    <Section>
      <PageHeader
        title="API catalogue"
        subtitle={`${String(endpoints.length)} admin API endpoints the console calls, grouped by the layer that owns them. In development they are answered by mock data from src/mocks.`}
      />
      <Stack direction="row" spacing={1.5} sx={{ flexWrap: "wrap" }}>
        <TextField size="small" placeholder="Search path, id or summary" value={q} onChange={(e) => { setQ(e.target.value); }} sx={{ flex: "1 1 280px" }} slotProps={{ htmlInput: { "aria-label": "Search endpoints" } }} />
        <TextField select size="small" value={layer} onChange={(e) => { setLayer(e.target.value); }} sx={{ minWidth: 180 }} slotProps={{ htmlInput: { "aria-label": "Layer" } }}>
          {["All layers", ...layers].map((l) => <MenuItem key={l} value={l}>{l}</MenuItem>)}
        </TextField>
      </Stack>
      {byLayer.map(([l, list]) => (
        <Panel key={l} title={`${l} · ${String(list.length)} endpoints`}>
          {list.map((ep) => <EndpointRow key={ep.id} ep={ep} />)}
        </Panel>
      ))}
    </Section>
  );
}
