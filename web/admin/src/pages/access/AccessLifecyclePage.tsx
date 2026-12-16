// Users & access › Joiners, movers, leavers (/access/lifecycle).
// Data: access.getLifecycleSummary, access.listLifecycle, access.rules, access.handOverLifecycle.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/access";
import { useApiQuery } from "../../api/hooks";
import type { LifecycleRow } from "../../api/types/access";
import type { Column } from "../../components";
import {
  ActionButton,
  Columns,
  DataTable,
  Inline,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  StatGrid,
  Text,
} from "../../components";

const colsLifecycle: Column<LifecycleRow>[] = [
  { label: "Event", width: "11%", render: (r) => <RichCell status={r.event} /> },
  { label: "Person", width: "15%", render: (r) => <RichCell text={r.person} bold /> },
  { label: "Change", width: "22%", render: (r) => <RichCell text={r.change} /> },
  { label: "Date", width: "9%", render: (r) => <RichCell text={r.date} /> },
  { label: "What Utinix does", width: "29%", render: (r) => <RichCell text={r.utinixDoes} /> },
  {
    label: "",
    width: "14%",
    align: "right",
    render: (r) => (
      <Inline>
        <RichCell status={r.actions} />
        <ActionButton ep={api.handOverLifecycle} params={{ id: r.id }} label={"Hand over"} variant="primary" />
      </Inline>
    ),
  },
];

export default function AccessLifecyclePage() {
  const summary = useApiQuery(api.getLifecycleSummary);
  const qLifecycle = useApiQuery(api.listLifecycle);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Joiners, movers and leavers"}
              subtitle={
                "Changes from HR and the directory are applied automatically. Anything a person owns is handed over before they leave or move."
              }
              actions={
                <>
                  <ActionButton ep={api.rules} label={"Rules"} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <DataTable query={qLifecycle} columns={colsLifecycle} />
            <Columns cols={3}>
              <Panel>
                <Text bold>{"From HRMS"}</Text>
                <Text muted>{"Joining, transfer and retirement orders, daily at 01:00"}</Text>
              </Panel>
              <Panel>
                <Text bold>{"From the directory"}</Text>
                <Text muted>{"Account disabled → access removed within 15 minutes"}</Text>
              </Panel>
              <Panel>
                <Text bold>{"Local accounts"}</Text>
                <Text muted>{"Closed on their end date unless the sponsor extends"}</Text>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
