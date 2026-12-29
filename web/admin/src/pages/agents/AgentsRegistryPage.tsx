// Agents › Agent registry (/agents/registry).
// Every agent, its owner and autonomy level, filtered by status. A row opens the agent.
// Data: agents.listAgents.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { AgentRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { Icon, Loadable, PageHeader, PersonAvatar, RowTable, SegmentFilter, Section, StatusChip, Text, useNotify } from "../../components";
import { levelChip } from "./agentParts";

const columns: Column<AgentRow>[] = [
  { label: "Agent", width: "24%", render: (a) => <Box><b>{a.name}</b><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{a.trigger}</Box></Box> },
  { label: "Department", width: "11%", render: (a) => a.department },
  { label: "Owner", width: "15%", render: (a) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={a.owner} size={24} />{a.owner}</Box> },
  { label: "Autonomy", width: "18%", render: (a) => levelChip(a.level, a.levelLabel) },
  { label: "Runs (30d)", width: "9%", align: "right", render: (a) => a.runs },
  { label: "Clean runs", width: "9%", align: "right", render: (a) => (a.clean ? `${String(a.clean)}%` : "—") },
  { label: "Status", width: "14%", render: (a) => <StatusChip label={a.status === "In testing" ? "In test" : a.status} /> },
];

export default function AgentsRegistryPage() {
  const q = useApiQuery(api.listAgents);
  const navigate = useNavigate();
  const notify = useNotify();
  const [status, setStatus] = useState("All");
  return (
    <Section>
      <PageHeader
        title="Agent registry"
        subtitle="Every agent in the organisation, who owns it and how far it may act on its own."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { notify("Agent templates open in the workspace for owners"); }}>New agent template</Button>}
      />
      <Loadable query={q}>
        {(v) => {
          const rows = v.items.filter((a) => status === "All" || a.status === status);
          return (
            <>
              <Box sx={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 1.5 }}>
                <SegmentFilter label="Status" options={v.statuses} value={status} onChange={setStatus} />
                <Box sx={{ flex: 1 }} />
                <Text muted>{rows.length} agents</Text>
              </Box>
              <RowTable rows={rows} columns={columns} onRowClick={(a) => { void navigate(`/agent/${a.id}`); }} rowLabel={(a) => `Open ${a.name}`} />
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
