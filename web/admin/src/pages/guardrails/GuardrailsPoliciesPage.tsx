// Guardrails › Assistant policies (/guardrails/policies): one reviewed policy file per assistant.
// A row opens the file and its last change; the admin who made a change cannot approve it.
// Data: guardrails.listAssistantPolicies, guardrails.getAssistantPolicy, guardrails.approveAssistantPolicy.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import { useState } from "react";
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery, useApiSend } from "../../api/hooks";
import { CodeBlock, Icon, Loadable, PageHeader, PersonAvatar, RowTable, Section, SidePanel, StatusChip, Text } from "../../components";

function PolicyPanel({ id, onClose }: { id: string; onClose: () => void }) {
  const q = useApiQuery(api.getAssistantPolicy, { policyId: id });
  const send = useApiSend(api.approveAssistantPolicy);
  const p = q.data;
  return (
    <SidePanel
      open
      onClose={onClose}
      title={p ? `${p.row.assistant} policy` : "Policy"}
      sub="Reviewed policy file"
      footer={p ? <><Text muted>{p.approveNote}</Text><Box sx={{ flex: 1 }} />{p.row.status === "In review" ? <Button variant="contained" disabled={!p.canApprove} loading={send.pending} onClick={() => { send.send({}, { params: { policyId: id }, done: (r) => r.message }); }}>Approve</Button> : null}</> : null}
    >
      <Loadable query={q}>
        {(f) => (
          <>
            <Box sx={{ display: "flex", gap: 1, alignItems: "center" }}><StatusChip label={f.row.status} /><code style={{ fontSize: 12 }}>{f.row.version}</code><Text muted>changed {f.row.lastChange} by {f.row.changedBy}</Text></Box>
            <CodeBlock>{f.file}</CodeBlock>
            <Text bold>Last change</Text>
            <Box component="pre" sx={{ m: 0, p: 1.5, borderRadius: 2, bgcolor: "action.hover", fontSize: 12, overflowX: "auto" }}>
              <Box component="span" sx={{ display: "block", color: "error.main" }}>- {f.removed}</Box>
              <Box component="span" sx={{ display: "block", color: "success.main" }}>+ {f.added}</Box>
            </Box>
          </>
        )}
      </Loadable>
    </SidePanel>
  );
}

export default function GuardrailsPoliciesPage() {
  const q = useApiQuery(api.listAssistantPolicies);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section>
      <PageHeader title="Assistant policies" subtitle="One reviewed policy file per assistant. Changes need approval and pass the red-team suite first." />
      <Loadable query={q}>
        {(d) => (
          <RowTable
            rows={d.items}
            onRowClick={(r) => { setOpen(r.id); }}
            rowLabel={(r) => `Open the ${r.assistant} policy`}
            columns={[
              { label: "Assistant", width: "28%", render: (r) => <b style={{ fontSize: 13 }}>{r.assistant}</b> },
              { label: "Policy version", width: "14%", render: (r) => <code style={{ fontSize: 13 }}>{r.version}</code> },
              { label: "Reviewed by", width: "20%", render: (r) => <Box sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}><PersonAvatar name={r.reviewedBy} size={24} />{r.reviewedBy}</Box> },
              { label: "Last change", width: "14%", render: (r) => <Text>{r.lastChange}</Text> },
              { label: "Red-team", width: "10%", render: (r) => r.redTeam },
              { label: "Status", width: "12%", render: (r) => <StatusChip label={r.status} /> },
              { label: "", width: "2%", align: "right", render: () => <Icon name="right" fontSize="small" /> },
            ]}
          />
        )}
      </Loadable>
      {open ? <PolicyPanel id={open} onClose={() => { setOpen(null); }} /> : null}
    </Section>
  );
}
