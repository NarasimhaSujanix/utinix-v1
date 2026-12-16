// Agent run › overview (/agentrun/:id).
// Data: agents.getAgentrunOverview, agents.listAgentrunOverview, agents.stopRun.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { AgentrunOverviewRow } from "../../api/types/agents";
import type { Column } from "../../components";
import {
  ActionButton,
  Callout,
  Crumbs,
  DataTable,
  Loadable,
  NavLink,
  PageHeader,
  RichCell,
  Section,
  StatGrid,
  Text,
} from "../../components";

const colsOverview: Column<AgentrunOverviewRow>[] = [
  { label: "#", width: "5%", render: (r) => <RichCell text={r.name} /> },
  { label: "Step", width: "33%", render: (r) => <RichCell text={r.step} /> },
  { label: "System", width: "18%", render: (r) => <RichCell text={r.system} /> },
  { label: "Result", width: "14%", render: (r) => <RichCell status={r.result} /> },
  { label: "Time", width: "10%", render: (r) => <RichCell note={r.time} /> },
  { label: "Detail", width: "20%", render: (r) => <RichCell note={r.detail} /> },
];

export default function AgentrunOverviewPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getAgentrunOverview, { runId: id });
  const qOverview = useApiQuery(api.listAgentrunOverview, { runId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Agents", to: "/agents/runs" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={
                <>
                  <ActionButton ep={api.stopRun} params={{ runId: id }} label={"Stop this run"} variant="danger" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qOverview} columns={colsOverview} />
            <Callout>
              <Text>{"Full inputs, outputs and model calls for each step are in"}</Text>
              <NavLink to={"/monitoring/traces"}>{"Traces"}</NavLink>
              <Text>{", kept for 180 days."}</Text>
            </Callout>
          </>
        )}
      </Loadable>
    </Section>
  );
}
