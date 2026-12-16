// Agents › Agent registry (/agents/registry).
// Data: agents.listRegistry, agents.createAgentTemplate.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { RegistryRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { ActionButton, DataTable, Inline, PageHeader, RichCell, Section, Text } from "../../components";

const colsRegistry: Column<RegistryRow>[] = [
  { label: "Agent", width: "24%", render: (r) => <RichCell text={r.agent} note={r.agentNote} to={r.to} bold /> },
  { label: "Department", width: "11%", render: (r) => <RichCell text={r.department} /> },
  { label: "Owner", width: "15%", render: (r) => <RichCell text={r.owner} person={r.owner} /> },
  { label: "Autonomy", width: "18%", render: (r) => <RichCell status={r.autonomy} /> },
  { label: "Runs (30d)", width: "9%", align: "right", render: (r) => <RichCell text={r.runs30d} /> },
  { label: "Clean runs", width: "9%", align: "right", render: (r) => <RichCell text={r.cleanRuns} /> },
  { label: "Status", width: "14%", render: (r) => <RichCell status={r.status} /> },
];

export default function AgentsRegistryPage() {
  const qRegistry = useApiQuery(api.listRegistry);
  return (
    <Section>
      <PageHeader
        title={"Agent registry"}
        subtitle={"Every agent in the organisation, who owns it and how far it may act on its own."}
        actions={
          <>
            <ActionButton ep={api.createAgentTemplate} label={"New agent template"} variant="primary" />
          </>
        }
      />
      <Inline>
        <Text>{"All Active In review In testing Draft Blocked"}</Text>
        <Text muted>{"12 agents"}</Text>
      </Inline>
      <DataTable query={qRegistry} columns={colsRegistry} />
    </Section>
  );
}
