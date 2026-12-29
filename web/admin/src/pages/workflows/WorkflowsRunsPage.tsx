// Workflows › Runs (/workflows/runs).
// Every workflow run, the step it is at now and whether it will finish on time.
// Data: workflows.listWorkflowRuns.
import Box from "@mui/material/Box";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { WfRunRow } from "../../api/types/workflows";
import type { Column } from "../../components";
import { Loadable, NavLink, PageHeader, RowTable, SegmentFilter, Section, Text } from "../../components";
import { wfStatus } from "./wfParts";

const columns: Column<WfRunRow>[] = [
  { label: "Run", width: "9%", render: (r) => <NavLink to={`/wfrun/${r.id}`}>{r.id}</NavLink> },
  { label: "Workflow", width: "24%", render: (r) => r.workflow },
  { label: "Started by", width: "22%", render: (r) => <Box><Text>{r.startedBy}</Text><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{r.started}</Box></Box> },
  { label: "Now at", width: "21%", render: (r) => <Text>{r.nowAt}</Text> },
  { label: "Due", width: "8%", render: (r) => <Box component="span" sx={{ fontSize: 13, color: r.status === "Overdue" ? "error.main" : "inherit" }}>{r.due}</Box> },
  { label: "Status", width: "16%", render: (r) => wfStatus(r.status) },
];
const matches = (f: string, s: string) => f === "All" || (f === "Waiting" ? /Waiting/.test(s) : f === "Problems" ? /Overdue|Failed|guardrail/.test(s) : s === f);

export default function WorkflowsRunsPage() {
  const q = useApiQuery(api.listWorkflowRuns);
  const navigate = useNavigate();
  const [f, setF] = useState("All");
  return (
    <Section>
      <PageHeader title="Runs" subtitle="Every workflow run, where it is now and whether it will finish on time." />
      <Loadable query={q}>
        {(v) => {
          const rows = v.items.filter((r) => matches(f, r.status));
          return (
            <>
              <Box sx={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 1.5 }}>
                <SegmentFilter label="Status" options={v.filters} value={f} onChange={setF} />
                <Box sx={{ flex: 1 }} />
                <Text muted>{rows.length} runs</Text>
              </Box>
              <RowTable rows={rows} columns={columns} empty="No runs match" onRowClick={(r) => { void navigate(`/wfrun/${r.id}`); }} rowLabel={(r) => `Open run ${r.id}`} />
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
