// Guardrails › Personal data (/guardrails/pii): the India personal-data pack, a masking tester and
// custom patterns. Data: guardrails.listPii, guardrails.maskSample, guardrails.addPiiPattern (demo only
// until four-eyes ChangeRequests are stored, I-9).
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import MenuItem from "@mui/material/MenuItem";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/guardrails";
import { canWrite, guardrailsMock } from "../../config/capabilities";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { PiiMaskResult } from "../../api/types/guardrails";
import { Callout, Columns, Icon, Loadable, Modal, PageHeader, Panel, RowTable, Section, StatusChip, Text } from "../../components";

const SAMPLE = "Consumer 1120447188 (mobile 9830012345, PAN ABCDE1234F) says the October bill is wrong.";

function MaskTest({ onClose }: { onClose: () => void }) {
  const send = useApiSend(api.maskSample);
  const [text, setText] = useState(SAMPLE);
  const [out, setOut] = useState<PiiMaskResult | null>(null);
  return (
    <Modal open onClose={onClose} wide title="Test personal-data masking" footer={<Button onClick={onClose}>Close</Button>}>
      <TextField label="Sample text" multiline minRows={3} value={text} onChange={(e) => { setText(e.target.value); }} />
      <Box><Button variant="outlined" startIcon={<Icon name="play" fontSize="small" />} loading={send.pending} onClick={() => { send.send({ text }, { then: setOut }); }}>Mask</Button></Box>
      <Panel outlined>
        <Box sx={{ fontFamily: "ui-monospace, monospace", fontSize: 13, whiteSpace: "pre-wrap" }}>{out ? out.masked : "Result appears here"}</Box>
        {out ? <Box sx={{ display: "flex", gap: 0.75, flexWrap: "wrap" }}>{out.found.length ? out.found.map((f) => <StatusChip key={f.identifier} label={`${f.identifier} × ${String(f.count)}`} tone="sec" />) : <Text muted>Nothing to mask.</Text>}</Box> : null}
      </Panel>
      <Text muted>The sample is not stored or logged.</Text>
    </Modal>
  );
}

const ACTIONS = ["Mask", "Tokenise", "Block", "Allow"];

function AddPattern({ onClose }: { onClose: () => void }) {
  const send = useApiSend(api.addPiiPattern);
  const [name, setName] = useState("");
  const [pattern, setPattern] = useState("");
  const [where, setWhere] = useState({ inPrompts: "Mask", inAnswers: "Mask", inLogs: "Mask" });
  return (
    <Modal open onClose={onClose} title="Add a custom pattern" footer={<><Button onClick={onClose}>Cancel</Button><Button variant="contained" disabled={!name.trim() || !pattern.trim()} loading={send.pending} onClick={() => { send.send({ name, pattern, ...where }, { done: (r) => r.message, then: onClose }); }}>Add pattern</Button></>}>
      <TextField label="Name" placeholder="e.g. Employee number" value={name} onChange={(e) => { setName(e.target.value); }} />
      <TextField label="Pattern" placeholder="EMP\d{6}" value={pattern} onChange={(e) => { setPattern(e.target.value); }} slotProps={{ htmlInput: { style: { fontFamily: "ui-monospace, monospace" } } }} />
      <Columns cols={3}>
        {([["inPrompts", "In prompts"], ["inAnswers", "In answers"], ["inLogs", "In logs"]] as const).map(([k, l]) => (
          <TextField key={k} select label={l} value={where[k]} onChange={(e) => { setWhere({ ...where, [k]: e.target.value }); }}>{ACTIONS.map((a) => <MenuItem key={a} value={a}>{a}</MenuItem>)}</TextField>
        ))}
      </Columns>
    </Modal>
  );
}

export default function GuardrailsPiiPage() {
  const q = useApiQuery(api.listPii);
  const [dialog, setDialog] = useState<"test" | "add" | null>(null);
  return (
    <Section>
      <PageHeader
        title="Personal data"
        subtitle="The India personal-data pack: Indian identifiers and utility formats, masked in prompts, answers and logs."
        actions={<><Button startIcon={<Icon name="play" fontSize="small" />} onClick={() => { setDialog("test"); }}>Test with sample text</Button>{canWrite(api.addPiiPattern) ? <Button variant="contained" startIcon={<Icon name="plus" fontSize="small" />} onClick={() => { setDialog("add"); }}>Add custom pattern</Button> : null}</>}
      />
      <Loadable query={q}>
        {(d) => (
          <RowTable
            rows={d.items}
            columns={[
              { label: "Identifier", width: "18%", render: (r) => <Box><b style={{ fontSize: 13 }}>{r.identifier}</b>{r.custom ? <Box sx={{ fontSize: 12, color: "text.secondary" }}>Custom pattern</Box> : null}</Box> },
              { label: "How it is detected", width: "26%", render: (r) => (r.custom ? <code style={{ fontSize: 12 }}>{r.detection}</code> : <Text muted>{r.detection}</Text>) },
              { label: "In prompts", width: "12%", render: (r) => <StatusChip label={r.inPrompts} /> },
              { label: "In answers", width: "14%", render: (r) => <StatusChip label={r.inAnswers} /> },
              { label: "In logs", width: "10%", render: (r) => <StatusChip label={r.inLogs} /> },
              { label: "Example after masking", width: "20%", render: (r) => <code style={{ fontSize: 13 }}>{r.example}</code> },
            ]}
          />
        )}
      </Loadable>
      {/* Demo wording: the real policy masks consumer numbers (Shield, AD-SF-04). */}
      {guardrailsMock ? <Callout><b>Tokenise</b> replaces a consumer number with a token before the model sees it. Only the billing connector can resolve the token, inside Relay; the model, the logs and admins never see the number, and there is no unmask path.</Callout> : null}
      {dialog === "test" ? <MaskTest onClose={() => { setDialog(null); }} /> : null}
      {dialog === "add" ? <AddPattern onClose={() => { setDialog(null); }} /> : null}
    </Section>
  );
}
