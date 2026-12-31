// Guardrails › Topic rails (/guardrails/topics): what each assistant may talk about and the refusal
// it gives. Edits wait for a second admin. Data: guardrails.listTopicRails, guardrails.proposeTopicRail
// (demo only until four-eyes ChangeRequests are stored, I-9).
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/guardrails";
import { canWrite } from "../../config/capabilities";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { TopicRail } from "../../api/types/guardrails";
import { Columns, Icon, Loadable, Modal, PageHeader, Panel, Section, StatusChip, Text } from "../../components";

const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

function EditRail({ r, onClose }: { r: TopicRail; onClose: () => void }) {
  const send = useApiSend(api.proposeTopicRail);
  const [allowed, setAllowed] = useState(r.allowed.join("\n"));
  const [blocked, setBlocked] = useState(r.blocked.join("\n"));
  const [refusal, setRefusal] = useState(r.refusal);
  return (
    <Modal open onClose={onClose} wide title={`Topic rail · ${r.assistant}`} footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" loading={send.pending} onClick={() => { send.send({ allowed: lines(allowed), blocked: lines(blocked), refusal }, { params: { railId: r.id }, done: (x) => x.message, then: onClose }); }}>Test and submit</Button></>}>
      <Columns cols={2}>
        <TextField label="Allowed topics (one per line)" multiline minRows={5} value={allowed} onChange={(e) => { setAllowed(e.target.value); }} />
        <TextField label="Blocked (one per line)" multiline minRows={5} value={blocked} onChange={(e) => { setBlocked(e.target.value); }} />
      </Columns>
      <TextField label="Refusal message" multiline minRows={2} value={refusal} onChange={(e) => { setRefusal(e.target.value); }} />
      <Text muted>Proof re-runs the off-topic red-team suite, then a second admin signs the change off.</Text>
    </Modal>
  );
}

const Lbl = ({ children }: { children: string }) => <Box sx={{ fontSize: 12, fontWeight: 600, color: "text.secondary" }}>{children}</Box>;

export default function GuardrailsTopicsPage() {
  const q = useApiQuery(api.listTopicRails);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section>
      <PageHeader title="Topic rails" subtitle="Each assistant stays on its job. Off-topic or banned questions get a polite refusal you control." />
      <Loadable query={q}>
        {(d) => {
          const r = d.items.find((x) => x.id === open);
          return (
            <>
              <Columns cols={2}>
                {d.items.map((x) => (
                  <Panel key={x.id} outlined>
                    <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}><b style={{ flex: 1 }}>{x.assistant}</b>{x.pending ? <StatusChip label="Waiting for sign-off" tone="warn" /> : null}{canWrite(api.proposeTopicRail) ? <Button size="small" variant="outlined" startIcon={<Icon name="pencil" sx={{ fontSize: 14 }} />} onClick={() => { setOpen(x.id); }}>Edit</Button> : null}</Box>
                    <Lbl>Allowed topics</Lbl>
                    <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>{x.allowed.map((t) => <StatusChip key={t} label={t} tone="ok" />)}</Box>
                    <Lbl>Blocked</Lbl>
                    <Box sx={{ display: "flex", flexWrap: "wrap", gap: 0.75 }}>{x.blocked.map((t) => <StatusChip key={t} label={t} tone="err" />)}</Box>
                    <Lbl>Refusal message</Lbl>
                    <Box sx={{ p: 1.25, borderRadius: 2, border: "1px solid", borderColor: "divider", fontSize: 13 }}>{x.refusal}</Box>
                  </Panel>
                ))}
              </Columns>
              {r ? <EditRail r={r} onClose={() => { setOpen(null); }} /> : null}
            </>
          );
        }}
      </Loadable>
    </Section>
  );
}
