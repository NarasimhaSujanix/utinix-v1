// Agents › Autonomy policy (/agents/policy).
// The four levels, the highest level each department allows, default run limits and what is
// never allowed at any level.
// Data: agents.getAgentPolicy, agents.updateAgentPolicy.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Radio from "@mui/material/Radio";
import TextField from "@mui/material/TextField";
import { useState } from "react";
import * as api from "../../api/endpoints/agents";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AgentPolicyView } from "../../api/types/agents";
import { Columns, Heading, Icon, Loadable, PageHeader, Panel, RowTable, Section, SettingRow, StatusChip, Text } from "../../components";
import { levelChip } from "./agentParts";

const LIMITS: [keyof AgentPolicyView["limits"], string, string][] = [
  ["steps", "Steps", "Run stops when reached"],
  ["minutes", "Time", "Minutes of work"],
  ["cost", "Model cost", "₹ per run, from the department budget"],
  ["secondApprover", "Records changed", "Above this, a second approver is needed"],
];

function Policy({ v }: { v: AgentPolicyView }) {
  const send = useApiSend(api.updateAgentPolicy);
  const [limits, setLimits] = useState(v.limits);
  const L = [1, 2, 3, 4] as const;
  return (
    <>
      <RowTable
        rows={v.levels.map((l) => ({ ...l, id: String(l.level) }))}
        columns={[
          { label: "Level", width: "22%", render: (l) => levelChip(l.level, l.label) },
          { label: "What the agent may do", width: "48%", render: (l) => l.may },
          { label: "Before an agent reaches it", width: "30%", render: (l) => <Text muted>{l.before}</Text> },
        ]}
      />
      <Heading>Highest level per department</Heading>
      <RowTable
        rows={v.departments.map((d) => ({ ...d, id: d.department }))}
        columns={[
          { label: "Department", width: "28%", render: (d) => <b>{d.department}</b> },
          ...L.map((l) => ({
            label: `L${String(l)}`, width: "18%", align: "right" as const,
            render: (d: { department: string; max: number }) => <Radio size="small" checked={d.max === l} slotProps={{ input: { "aria-label": `${d.department} up to level ${String(l)}` } }} onChange={() => { send.send({ departments: { [d.department]: l } }, { done: (r) => r.message }); }} />,
          })),
        ]}
      />
      <Columns cols={2}>
        <Panel title="Default limits per run" outlined>
          {LIMITS.map(([k, label, note]) => (
            <SettingRow key={k} label={label} note={note}>
              <TextField size="small" type="number" sx={{ width: 100 }} value={limits[k]} slotProps={{ htmlInput: { "aria-label": label } }} onChange={(e) => { setLimits({ ...limits, [k]: Number(e.target.value) }); }} />
            </SettingRow>
          ))}
          <Box sx={{ display: "flex", justifyContent: "flex-end" }}><Button variant="contained" loading={send.pending} onClick={() => { send.send({ limits }, { done: (r) => r.message }); }}>Save policy</Button></Box>
        </Panel>
        <Panel title="Never allowed, at any level" outlined>
          {v.never.map((x) => <Box key={x} sx={{ display: "flex", gap: 1, alignItems: "center", fontSize: 13 }}><Icon name="lock" fontSize="small" /><Box sx={{ flex: 1 }}>{x}</Box><StatusChip label="Locked" tone="err" /></Box>)}
          <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Locked by the platform. Changing this list needs two security admins and a new release.</Box>
        </Panel>
      </Columns>
    </>
  );
}

export default function AgentsPolicyPage() {
  const q = useApiQuery(api.getAgentPolicy);
  return (
    <Section>
      <PageHeader title="Autonomy policy" subtitle="How far agents may act on their own, per department. Owners can choose a lower level; higher levels need IT approval and a clean test record." />
      <Loadable query={q}>{(v) => <Policy v={v} />}</Loadable>
    </Section>
  );
}
