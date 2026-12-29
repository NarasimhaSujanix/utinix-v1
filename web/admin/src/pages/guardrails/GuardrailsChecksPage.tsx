// Guardrails › Checks (/guardrails/checks): the guardrails on every request. A row opens the check;
// a change is tested in Proof and signed off by a second admin before it goes live (I-9).
// Data: guardrails.listChecks, guardrails.proposeCheckChange, guardrails.listPolicyChanges.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import MenuItem from "@mui/material/MenuItem";
import Slider from "@mui/material/Slider";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/guardrails";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { CheckRow, ChecksView } from "../../api/types/guardrails";
import { Callout, Field, Icon, IconBox, KeyValues, Loadable, PageHeader, RowTable, Section, SidePanel, StatusChip, Text } from "../../components";

function CheckPanel({ c, view, onClose }: { c: CheckRow; view: ChecksView; onClose: () => void }) {
  const send = useApiSend(api.proposeCheckChange);
  const [mode, setMode] = useState(c.mode);
  const [onFailure, setOnFailure] = useState(c.onFailure);
  const [sens, setSens] = useState(80);
  const [langs, setLangs] = useState(view.languages.slice(0, 3));
  return (
    <SidePanel
      open
      onClose={onClose}
      title={c.name}
      sub={`${c.stage} check · rule ${c.rule}`}
      icon={<IconBox icon="shield" />}
      footer={<><Button onClick={onClose}>Cancel</Button><Box sx={{ flex: 1 }} /><Button variant="contained" loading={send.pending} onClick={() => { send.send({ mode, onFailure, sensitivity: sens / 100, languages: langs }, { params: { checkId: c.id }, done: (r) => r.message, then: onClose }); }}>Test and submit</Button></>}
    >
      <Text>{c.catches}</Text>
      {c.pending ? <Callout>Waiting for sign-off: {c.pending}</Callout> : null}
      <TextField select label="Mode" value={mode} onChange={(e) => { setMode(e.target.value === "Monitor" ? "Monitor" : "Enforce"); }}>
        <MenuItem value="Enforce">Enforce – act on every request</MenuItem>
        <MenuItem value="Monitor">Monitor – log only</MenuItem>
      </TextField>
      <TextField select label="On failure" value={onFailure} onChange={(e) => { setOnFailure(e.target.value); }}>
        {[...new Set([c.onFailure, ...view.failureOptions])].map((o) => <MenuItem key={o} value={o}>{o}</MenuItem>)}
      </TextField>
      <Field label={`Sensitivity: ${(sens / 100).toFixed(2)}`} hint="Higher catches more but may block real questions. Proof re-tests before saving.">
        <Slider value={sens} min={50} max={99} onChange={(_, v) => { setSens(typeof v === "number" ? v : sens); }} aria-label="Sensitivity" />
      </Field>
      <Field label="Languages">
        <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1 }}>
          {view.languages.map((l) => (
            <FormControlLabel key={l} label={l} control={<Checkbox size="small" checked={langs.includes(l)} onChange={(e) => { setLangs(e.target.checked ? [...langs, l] : langs.filter((x) => x !== l)); }} />} />
          ))}
        </Box>
      </Field>
      <KeyValues items={[{ label: "Triggered (24 h)", value: c.last24h.toLocaleString("en-IN") }, { label: "Tests for this rule", value: `${String(c.tests)} · all passing` }, { label: "Applies to", value: "All assistants" }]} />
    </SidePanel>
  );
}

function History({ onClose }: { onClose: () => void }) {
  const q = useApiQuery(api.listPolicyChanges);
  return (
    <SidePanel open onClose={onClose} title="Change history" sub="Checks, topic rails and assistant policies" icon={<IconBox icon="clock" tone="sec" />}>
      <Loadable query={q}>
        {(d) => d.items.map((c) => (
          <Box key={c.id} sx={{ display: "flex", gap: 1.5, alignItems: "flex-start", fontSize: 13, py: 0.5 }}>
            <Icon name={c.status === "Approved" ? "check" : "clock"} fontSize="small" />
            <Box sx={{ flex: 1 }}><b>{c.what}</b><Box sx={{ color: "text.secondary", fontSize: 12 }}>{c.change} · {c.by} · {c.when}</Box></Box>
            <StatusChip label={c.status} tone={c.status === "Approved" ? "ok" : "warn"} />
          </Box>
        ))}
      </Loadable>
    </SidePanel>
  );
}

export default function GuardrailsChecksPage() {
  const q = useApiQuery(api.listChecks);
  const [open, setOpen] = useState<string | null>(null);
  const [history, setHistory] = useState(false);
  return (
    <Section>
      <PageHeader
        title="Checks"
        subtitle="Eleven guardrails on the path of every request. Each rule has tests that Proof re-runs before any change goes live."
        actions={<Button startIcon={<Icon name="clock" fontSize="small" />} onClick={() => { setHistory(true); }}>Change history</Button>}
      />
      <Loadable query={q}>
        {(view) => {
          const c = view.items.find((x) => x.id === open);
          return (
            <>
              <RowTable
                rows={view.items}
                onRowClick={(r) => { setOpen(r.id); }}
                rowLabel={(r) => `Open ${r.name}`}
                columns={[
                  { label: "Check", width: "22%", render: (r) => <Box><b style={{ fontSize: 13 }}>{r.name}</b>{r.pending ? <Box sx={{ fontSize: 12, color: "warning.main" }}>Change waiting for sign-off</Box> : null}</Box> },
                  { label: "Where", width: "10%", render: (r) => <StatusChip label={r.stage} tone="mut" /> },
                  { label: "What it catches", width: "30%", render: (r) => <Text>{r.catches}</Text> },
                  { label: "On failure", width: "14%", render: (r) => <Text>{r.onFailure}</Text> },
                  { label: "Mode", width: "10%", render: (r) => <StatusChip label={r.mode} /> },
                  { label: "24 h", width: "7%", align: "right", render: (r) => r.last24h.toLocaleString("en-IN") },
                  { label: "Rule", width: "7%", render: (r) => <code style={{ fontSize: 12 }}>{r.rule}</code> },
                ]}
              />
              {c ? <CheckPanel key={c.id} c={c} view={view} onClose={() => { setOpen(null); }} /> : null}
            </>
          );
        }}
      </Loadable>
      {history ? <History onClose={() => { setHistory(false); }} /> : null}
    </Section>
  );
}
