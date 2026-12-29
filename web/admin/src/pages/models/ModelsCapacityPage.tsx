// Models & GPUs › Capacity planner (/models/capacity): move the sliders to see the profile and GPUs
// a load needs, against what is serving now, and the forecast peak. A what-if view only: nothing
// changes on the servers. Data: models.planCapacity.
import Box from "@mui/material/Box";
import Slider from "@mui/material/Slider";
import { useState } from "react";
import * as api from "../../api/endpoints/models";
import { useApiQuery } from "../../api/hooks";
import { BarChart, Field, Loadable, PageHeader, Panel, Section, Split, Text } from "../../components";

const Big = ({ label, value }: { label: string; value: string }) => (
  <Box><Box sx={{ fontSize: 12, color: "text.secondary" }}>{label}</Box><Box sx={{ fontSize: 28, fontWeight: 700 }}>{value}</Box></Box>
);

export default function ModelsCapacityPage() {
  const [users, setUsers] = useState(1200);
  const [reason, setReason] = useState(60);
  const [voice, setVoice] = useState(150);
  const q = useApiQuery(api.planCapacity, undefined, { users: String(users), reasonShare: String(reason), voice: String(voice) }, { keepPrevious: true });
  const num = (set: (n: number) => void) => (_: Event, v: number | number[]) => { if (typeof v === "number") set(v); };
  return (
    <Section>
      <PageHeader title="Capacity planner" subtitle="Warns before a server saturates. Sized profiles map users and model tier to a tested GPU setting." />
      <Split>
        <Panel title="Plan">
          <Field label={`Active users at peak: ${users.toLocaleString("en-IN")}`}><Slider value={users} min={100} max={5000} step={100} onChange={num(setUsers)} aria-label="Active users at peak" /></Field>
          <Field label={`Share using Reason: ${String(reason)}%`}><Slider value={reason} min={10} max={100} step={5} onChange={num(setReason)} aria-label="Share using Reason" /></Field>
          <Field label={`Voice users: ${String(voice)}`}><Slider value={voice} min={0} max={1500} step={50} onChange={num(setVoice)} aria-label="Voice users" /></Field>
        </Panel>
        <Loadable query={q}>
          {(p) => (
            <Panel title="Recommendation" outlined>
              <Box sx={{ display: "flex", gap: 3, flexWrap: "wrap" }}>
                <Big label="Profile" value={p.profile} />
                <Big label="80 GB GPUs (Reason)" value={String(p.gpus80)} />
                <Big label="48 GB GPUs (Swift, search, voice)" value={String(p.gpus48)} />
              </Box>
              <Text muted>You have {p.have80} × 80 GB and {p.have48} × 48 GB serving now. {p.enough ? "Current pools cover this load with headroom." : <Box component="b" sx={{ color: "error.main" }}>Add capacity before this load.</Box>}</Text>
              <Text muted>A what-if view only. Nothing changes on the servers.</Text>
            </Panel>
          )}
        </Loadable>
      </Split>
      <Loadable query={q}>{(p) => <Panel title="Forecast peak load" aside={<Text muted>next 8 weeks · month-end billing spikes</Text>}><BarChart series={p.forecast} /></Panel>}</Loadable>
    </Section>
  );
}
