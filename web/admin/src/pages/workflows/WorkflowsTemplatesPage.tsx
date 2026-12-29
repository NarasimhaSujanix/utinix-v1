// Workflows › Templates (/workflows/templates).
// Ready-made workflows for utility work; "Use template" makes a draft copy.
// Data: workflows.listWorkflowTemplates, workflows.createWorkflow.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import { useNavigate } from "react-router";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { Columns, Icon, Loadable, PageHeader, Panel, Section, Text } from "../../components";
import { NewWorkflow, TypeIcon } from "./wfParts";

export default function WorkflowsTemplatesPage() {
  const q = useApiQuery(api.listWorkflowTemplates);
  const send = useApiSend(api.createWorkflow);
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Templates"
        subtitle="Ready-made workflows for utility work. Start from one, then change steps, approvers and deadlines to fit your offices."
        actions={<Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setCreating(true); }}>New workflow</Button>}
      />
      <Loadable query={q}>
        {(v) => (
          <Columns cols={3}>
            {v.items.map((t) => (
              <Panel key={t.index} outlined>
                <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><TypeIcon t="trigger" size={26} /><b>{t.name}</b></Box>
                <Box component="span" sx={{ fontSize: 12, color: "text.secondary" }}>{t.department} · {t.steps} steps</Box>
                <Box sx={{ flex: 1 }}><Text>{t.description}</Text></Box>
                <Box>
                  <Button size="small" variant="outlined" onClick={() => { send.send({ name: `${t.name} (copy)`, department: t.department, template: t.index }, { done: () => "Draft created · test it before you publish", then: (w) => { void navigate(`/workflow/${w.id}/builder`); } }); }}>Use template</Button>
                </Box>
              </Panel>
            ))}
          </Columns>
        )}
      </Loadable>
      {creating ? <NewWorkflow onClose={() => { setCreating(false); }} /> : null}
    </Section>
  );
}
