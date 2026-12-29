// Agents › one agent (/agent/:id).
// Its level and status, why it is blocked if it is, its connectors, release check, recent runs, the
// autonomy its department allows, and the owner actions (approve, send back, pause, stop runs).
// Data: agents.getAgent, agents.agentAction.
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import FormControlLabel from "@mui/material/FormControlLabel";
import Radio from "@mui/material/Radio";
import { useParams } from "react-router";
import * as api from "../../api/endpoints/agents";
import { useApiQuery, useApiSend } from "../../api/hooks";
import type { AgentAction, AgentDetail } from "../../api/types/agents";
import { Breakdown, Callout, Crumbs, Heading, Icon, KeyValues, Loadable, NavLink, PageHeader, Panel, RowTable, Section, Split, StatusChip, Text } from "../../components";
import { levelChip } from "./agentParts";
import { AgentConnectors } from "./AgentConnectors";

function Agent({ a }: { a: AgentDetail }) {
  const send = useApiSend(api.agentAction);
  const act = (b: AgentAction) => { send.send(b, { params: { agentId: a.id }, done: (r) => r.message }); };
  const actions = a.status === "In review"
    ? <><Button onClick={() => { act({ action: "send-back" }); }}>Send back</Button><Button variant="contained" onClick={() => { act({ action: "approve" }); }}>Approve</Button></>
    : a.status === "Blocked" ? <Button onClick={() => { act({ action: "explain" }); }}>Explain to owner</Button>
    : <>
      {a.status === "Paused"
        ? <Button startIcon={<Icon name="play" fontSize="small" />} onClick={() => { act({ action: "resume" }); }}>Resume</Button>
        : <Button startIcon={<Icon name="pause" fontSize="small" />} onClick={() => { act({ action: "pause" }); }}>Pause</Button>}
      <Button color="error" variant="contained" startIcon={<Icon name="stop" fontSize="small" />} onClick={() => { act({ action: "stop-runs" }); }}>Stop runs</Button>
    </>;
  return (
    <>
      <PageHeader title={a.name} subtitle={`${a.department} · owned by ${a.owner} · ${a.trigger}`} actions={actions} />
      <Box sx={{ display: "flex", alignItems: "center", gap: 1, flexWrap: "wrap" }}>
        {levelChip(a.level, a.levelLabel)}<StatusChip label={a.status === "In testing" ? "In test" : a.status} /><Text muted>Department allows up to level {a.maxLevel}</Text>
      </Box>
      {a.blockedReason ? <Callout severity="error"><b>Blocked by policy.</b> {a.blockedReason}</Callout> : null}
      <Split>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <AgentConnectors id={a.id} name={a.name} owner={a.owner} />
          <Panel title="Release check" outlined>
            <Breakdown items={a.checks.map((c) => ({ label: c.label, value: `${String(c.pct)}%`, pct: c.pct }))} />
            <Box component="span" sx={{ fontSize: 12, color: "text.disabled" }}>Proof runs these on every change to the agent.</Box>
          </Panel>
          <Heading>Recent runs</Heading>
          <RowTable
            rows={a.recent}
            columns={[
              { label: "Run", width: "20%", render: (r) => <NavLink to={`/agentrun/${r.id}`}>{r.id}</NavLink> },
              { label: "Started", width: "24%", render: (r) => r.started },
              { label: "Step", width: "36%", render: (r) => <Text>{r.step}</Text> },
              { label: "Status", width: "20%", render: (r) => <StatusChip label={r.status} tone="mut" /> },
            ]}
            empty="No runs in the last 30 days."
          />
        </Box>
        <Box sx={{ display: "flex", flexDirection: "column", gap: 2 }}>
          <Panel title="Autonomy">
            {a.levels.map((l) => (
              <FormControlLabel
                key={l.level}
                sx={{ m: 0, opacity: l.level > a.maxLevel ? 0.5 : 1, "& .MuiFormControlLabel-label": { fontSize: 13 } }}
                control={<Radio size="small" checked={a.level === l.level} disabled={l.level > a.maxLevel} onChange={() => { act({ action: "set-level", level: l.level }); }} />}
                label={`L${String(l.level)} · ${l.label}`}
              />
            ))}
          </Panel>
          <Panel title="Last 30 days">
            <KeyValues items={[{ label: "Runs", value: String(a.runs) }, { label: "Clean runs", value: a.clean ? `${String(a.clean)}%` : "—" }, { label: "Model cost", value: `₹ ${String(a.cost)}` }, { label: "Runs as", value: a.runsAs }]} />
          </Panel>
        </Box>
      </Split>
    </>
  );
}

export default function AgentPage() {
  const { id = "" } = useParams();
  const q = useApiQuery(api.getAgent, { agentId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Agents", to: "/agents/overview" }, { label: "Registry", to: "/agents/registry" }]} />
      <Loadable query={q}>{(a) => <Agent a={a} />}</Loadable>
    </Section>
  );
}
