// Assistants › Owner changes (/assistants/owners).
// What owners changed from the workspace, what waits for IT (approve, or decline with a reason),
// and the switches for what owners may change.
// Data: assistants.getOwnerChanges and the owner-change actions.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import { Link as RouterLink } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { OwnerChange, OwnerRule } from "../../api/types/assistants";
import type { Column } from "../../components";
import { Loadable, Modal, PageHeader, PersonAvatar, RowTable, Section, StatGrid, StatusChip, Text } from "../../components";
import { AssistantTabs } from "./AssistantsLibraryPage";

const H2 = ({ children }: { children: string }) => <Typography component="h2" sx={{ fontSize: 18, fontWeight: 600, mt: 1 }}>{children}</Typography>;
const who = (c: OwnerChange) => (
  <Box sx={{ display: "flex", alignItems: "center", gap: 1, fontSize: 13 }}>
    <PersonAvatar name={c.owner} size={24} />
    <Link component={RouterLink} to={`/user/${c.ownerId}`}>{c.owner}</Link>
  </Box>
);
const asst = (c: OwnerChange) => <Link component={RouterLink} to={`/assistant/${c.assistantId}`}>{c.assistant}</Link>;

function Decline({ c, onClose }: { c: OwnerChange; onClose: () => void }) {
  const [reason, setReason] = useState("");
  const send = useApiSend(api.declineOwnerChange);
  return (
    <Modal open onClose={onClose} title="Decline this change" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ reason }, { params: { index: String(c.index) }, done: (r) => r.message, then: onClose }); }}>Decline</Button></>}>
      <Text muted>{c.change}</Text>
      <TextField label={`Reason for ${c.owner}`} multiline minRows={3} placeholder="e.g. Feeder master list has consumer addresses – use the masked version instead" value={reason} onChange={(e) => { setReason(e.target.value); }} />
    </Modal>
  );
}

export default function AssistantsOwnersPage() {
  const q = useApiQuery(api.getOwnerChanges);
  const approve = useApiSend(api.approveOwnerChange);
  const rule = useApiSend(api.updateOwnerRule);
  const [declining, setDeclining] = useState<OwnerChange | null>(null);
  const waitingCols: Column<OwnerChange & { id: string }>[] = [
    { label: "Assistant", width: "20%", render: asst },
    { label: "Owner", width: "16%", render: who },
    { label: "Change", width: "34%", render: (c) => <Box><Text>{c.change}</Text><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{c.check}</Box></Box> },
    { label: "Kind", width: "14%", render: (c) => <StatusChip label={c.kind} tone="mut" /> },
    {
      label: "", width: "16%", align: "right",
      render: (c) => (
        <Box sx={{ display: "flex", gap: 1, justifyContent: "flex-end" }}>
          <Button size="small" onClick={() => { setDeclining(c); }}>Decline</Button>
          <Button size="small" variant="contained" onClick={() => { approve.send({}, { params: { index: String(c.index) }, done: (r) => r.message }); }}>Approve</Button>
        </Box>
      ),
    },
  ];
  const publishedCols: Column<OwnerChange & { id: string }>[] = [
    { label: "Assistant", width: "20%", render: asst },
    { label: "Owner", width: "16%", render: who },
    { label: "Change", width: "38%", render: (c) => <Box><Text>{c.change}</Text><Box component="span" sx={{ display: "block", fontSize: 12, color: "text.secondary" }}>{c.kind}</Box></Box> },
    { label: "Release check", width: "14%", render: (c) => <Text>{c.check}</Text> },
    { label: "When", width: "12%", render: (c) => <Text muted>{c.when}</Text> },
  ];
  const ruleCols: Column<OwnerRule & { id: string }>[] = [
    { label: "Change", width: "52%", render: (r) => r.change },
    { label: "Owner can make it", width: "24%", render: (r) => <Switch size="small" checked={r.owner} slotProps={{ input: { "aria-label": `Owner can: ${r.change}` } }} onChange={(_, on) => { rule.send({ owner: on }, { params: { index: String(r.index) }, done: (x) => x.message }); }} /> },
    { label: "Goes live without IT", width: "24%", render: (r) => (r.owner ? <Switch size="small" checked={r.withoutIt} slotProps={{ input: { "aria-label": `Without IT: ${r.change}` } }} onChange={(_, on) => { rule.send({ withoutIt: on }, { params: { index: String(r.index) }, done: (x) => x.message }); }} /> : <Text muted>IT only</Text>) },
  ];
  const keyed = <T extends { index: number }>(xs: T[]) => xs.map((x) => ({ ...x, id: String(x.index) }));
  return (
    <Section>
      <PageHeader title="Assistants" subtitle="Each ready-made assistant has an owner who changes it from the workspace. Here is what they changed, and what waits for IT." />
      <AssistantTabs />
      <Loadable query={q}>
        {(v) => (
          <>
            <StatGrid stats={v.stats} />
            <H2>Waiting for IT</H2>
            <RowTable rows={keyed(v.waiting)} columns={waitingCols} empty="Nothing waiting." />
            <H2>Published by owners</H2>
            <RowTable rows={keyed(v.published)} columns={publishedCols} />
            <H2>What owners can change</H2>
            <RowTable rows={keyed(v.rules)} columns={ruleCols} />
            <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Every owner change still passes the release gate in Proof. Guardrails, citations and model limits can never be changed by owners.</Box>
          </>
        )}
      </Loadable>
      {declining ? <Decline c={declining} onClose={() => { setDeclining(null); }} /> : null}
    </Section>
  );
}
