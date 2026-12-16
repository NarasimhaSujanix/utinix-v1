// Agents › Tool permissions (/agents/tools).
// Data: agents.listTools.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/agents";
import { useApiQuery } from "../../api/hooks";
import type { ToolsRow } from "../../api/types/agents";
import type { Column } from "../../components";
import { Callout, DataTable, NavLink, PageHeader, RichCell, Section, Text } from "../../components";

const colsTools: Column<ToolsRow>[] = [
  { label: "System", width: "22%", render: (r) => <RichCell text={r.system} bold /> },
  { label: "Level 1", width: "17%", render: (r) => <RichCell status={r.level1} /> },
  { label: "Level 2", width: "19%", render: (r) => <RichCell status={r.level2} /> },
  { label: "Level 3", width: "22%", render: (r) => <RichCell status={r.level3} /> },
  { label: "Level 4", width: "20%", render: (r) => <RichCell status={r.level4} /> },
];

export default function AgentsToolsPage() {
  const qTools = useApiQuery(api.listTools);
  return (
    <Section>
      <PageHeader
        title={"Tool permissions"}
        subtitle={
          "What an agent may do in each connected system, at each autonomy level. The tighter of this table and the person’s own access always applies."
        }
      />
      <DataTable query={qTools} columns={colsTools} />
      <Callout>
        <Text>{"Tools come from"}</Text>
        <NavLink to={"/integrations/installed"}>{"installed connectors"}</NavLink>
        <Text>{". A new connector is blocked for agents until a security admin sets its row here."}</Text>
      </Callout>
    </Section>
  );
}
