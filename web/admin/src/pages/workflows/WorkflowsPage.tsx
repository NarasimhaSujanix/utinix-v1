// Workflows › All workflows (/workflows/all).
// Every workflow, who owns it and how it is doing, filtered by status.
// Data: workflows.listWorkflows, workflows.createWorkflow.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { WorkflowRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import { Icon, Loadable, NavLink, PageHeader, PersonAvatar, RowTable, SegmentFilter, Section, StatusChip, Text } from "../../components";
import { NewWorkflow } from "./wfParts";

const columns: Column<WorkflowRow>[] = [
  { label: "Workflow", width: "30%", render: (w) => <Box><NavLink to={`/workflow/${w.id}/builder`}><b>{w.name}</b></NavLink><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{w.stepCount} steps · v{w.version}</Box></Box> },
  { label: "Department", width: "11%", render: (w) => w.department },
  { label: "Owner", width: "15%", render: (w) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={w.owner} size={24} /><NavLink to={`/user/${w.ownerId}`}>{w.owner}</NavLink></Box> },
  { label: "Starts from", width: "16%", render: (w) => <Text>{w.starts}</Text> },
  { label: "Runs (30d)", width: "9%", align: "right", render: (w) => w.runs.toLocaleString("en-IN") },
  { label: "On time", width: "8%", align: "right", render: (w) => (w.runs ? `${String(w.onTime)}%` : "—") },
  { label: "Status", width: "11%", render: (w) => <StatusChip label={w.status} /> },
];

export default function WorkflowsPage() {
  const q = useApiQuery(api.listWorkflows);
  const [status, setStatus] = useState("All");
  const [creating, setCreating] = useState(false);
  return (
    <Section>
      <PageHeader title="All workflows" subtitle="Every workflow, who owns it and how it is doing." actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setCreating(true); }}>New workflow</Button>} />
      <Loadable query={q}>
        {(v) => {
          const rows = v.items.filter((w) => status === "All" || w.status === status);
          return (
            <>
              <Box sx={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 1.5 }}>
                <SegmentFilter label="Status" options={v.statuses} value={status} onChange={setStatus} />
                <Box sx={{ flex: 1 }} />
                <Text muted>{rows.length} workflows</Text>
              </Box>
              <RowTable rows={rows} columns={columns} empty="No workflows match" />
            </>
          );
        }}
      </Loadable>
      {creating ? <NewWorkflow onClose={() => { setCreating(false); }} /> : null}
    </Section>
  );
}
