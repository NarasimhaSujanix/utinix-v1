// Workflows › Tasks with people (/workflows/tasks).
// Steps waiting on an officer. Remind one person or everyone, or reassign a task.
// Data: workflows.listWorkflowTasks, remindWorkflowTask(s), reassignWorkflowTask.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { WfTask } from "../../api/types/workflows";
import type { Column } from "../../components";
import { Callout, Icon, Loadable, NavLink, PageHeader, PersonAvatar, RowTable, Section, StatGrid } from "../../components";
import { Reassign, wfStatus } from "./wfParts";

export default function WorkflowsTasksPage() {
  const q = useApiQuery(api.listWorkflowTasks);
  const all = useApiSend(api.remindWorkflowTasks);
  const one = useApiSend(api.remindWorkflowTask);
  const [reassign, setReassign] = useState<string | null>(null);
  const cols: Column<WfTask>[] = [
    { label: "Task", width: "24%", render: (t) => <Box><b>{t.step}</b><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{t.workflow}</Box></Box> },
    { label: "Run", width: "9%", render: (t) => <NavLink to={`/wfrun/${t.runId}`}>{t.runId}</NavLink> },
    { label: "Assigned to", width: "30%", render: (t) => <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}><PersonAvatar name={t.userName} size={24} /><Box><NavLink to={`/user/${t.userId}`}>{t.userName}</NavLink><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{t.role}</Box></Box></Box> },
    { label: "Due", width: "10%", render: (t) => <Box component="span" sx={{ fontSize: 13, color: t.state === "Overdue" ? "error.main" : "inherit" }}>{t.due}</Box> },
    { label: "Status", width: "12%", render: (t) => wfStatus(t.state) },
    {
      label: "", width: "15%", align: "right",
      render: (t) => <Box sx={{ display: "flex", justifyContent: "flex-end", gap: 0.5 }}><Button size="small" variant="outlined" onClick={() => { one.send({}, { params: { taskId: t.id }, done: (r) => r.message }); }}>Remind</Button><Button size="small" onClick={() => { setReassign(t.id); }}>Reassign</Button></Box>,
    },
  ];
  return (
    <Section>
      <PageHeader
        title="Tasks with people"
        subtitle="Steps waiting on an officer: approvals, inspections and reviews. People act on them in the workspace or the mobile app; you can remind or reassign."
        actions={<Button startIcon={<Icon name="bell" fontSize="small" />} loading={all.pending} onClick={() => { all.send({}, { done: (r) => r.message }); }}>Remind all</Button>}
      />
      <Loadable query={q}>{(v) => <><StatGrid stats={v.stats} /><RowTable rows={v.items} columns={cols} /></>}</Loadable>
      <Callout>Deadlines come from each step. When one passes, the task is escalated one level up the starter’s office hierarchy and the owner is told.</Callout>
      {reassign ? <Reassign taskId={reassign} onClose={() => { setReassign(null); }} /> : null}
    </Section>
  );
}
