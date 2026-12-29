// Workflows › Start forms (/workflows/forms).
// Forms staff use to start a workflow; a form opens as a preview of how staff see it.
// Data: workflows.listStartForms.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import type { StartForm } from "../../api/types/workflows";
import { Icon, KeyValues, Loadable, NavLink, PageHeader, RowTable, Section, SidePanel, StatusChip, Text, useNotify } from "../../components";

function Field({ label }: { label: string }) {
  if (/document|attach|photo|certificate|proof/i.test(label)) {
    return <Box><Text muted>{label}</Text><Box sx={{ p: 1.75, border: "1.5px dashed", borderColor: "divider", borderRadius: 3, textAlign: "center", fontSize: 13, color: "text.secondary", display: "flex", gap: 1, justifyContent: "center" }}><Icon name="upload" fontSize="small" />Add files</Box></Box>;
  }
  if (/category|type/i.test(label)) return <TextField select label={label} value=""><MenuItem value="">Choose…</MenuItem></TextField>;
  return <TextField label={label} />;
}

export default function WorkflowsFormsPage() {
  const q = useApiQuery(api.listStartForms);
  const notify = useNotify();
  const [open, setOpen] = useState<StartForm | null>(null);
  return (
    <Section>
      <PageHeader title="Start forms" subtitle="Forms staff see in the workspace and mobile app under Tasks → Start. Submitting one starts its workflow." />
      <Loadable query={q}>
        {(v) => (
          <RowTable
            rows={v.items.map((f) => ({ ...f, id: String(f.index) }))}
            columns={[
              { label: "Form", width: "28%", render: (f) => <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><Link component="button" underline="hover" onClick={() => { setOpen(f); }}><b>{f.name}</b></Link>{f.status !== "Live" ? <StatusChip label={f.status} /> : null}</Box> },
              { label: "Workflow", width: "24%", render: (f) => <NavLink to={`/workflow/${f.workflowId}/builder`}>{f.workflow}</NavLink> },
              { label: "Fields", width: "24%", render: (f) => <Text>{f.fields.join(", ")}</Text> },
              { label: "Who can start", width: "14%", render: (f) => <Text>{f.who}</Text> },
              { label: "Started (30d)", width: "10%", align: "right", render: (f) => f.started },
            ]}
          />
        )}
      </Loadable>
      <SidePanel
        open={open !== null}
        onClose={() => { setOpen(null); }}
        title={open?.name ?? ""}
        sub={open ? `Start form · ${open.workflow}` : ""}
        footer={<Button variant="outlined" onClick={() => { notify("Form fields saved"); }}>Edit fields</Button>}
      >
        {open ? (
          <>
            <Text muted>How it looks to staff in the workspace and mobile app.</Text>
            {open.fields.map((f) => <Field key={f} label={f} />)}
            <KeyValues items={[{ label: "Who can start", value: open.who }, { label: "Starts", value: <NavLink to={`/workflow/${open.workflowId}/builder`}>{open.workflow}</NavLink> }]} />
          </>
        ) : null}
      </SidePanel>
    </Section>
  );
}
