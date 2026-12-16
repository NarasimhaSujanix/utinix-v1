// Monitoring & audit › Usage & adoption (/monitoring/usage).
// Data: monitoring.getUsageSummary, monitoring.listUsage.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import type { UsageRow } from "../../api/types/monitoring";
import type { Column } from "../../components";
import {
  BarChart,
  Breakdown,
  Columns,
  DataTable,
  FilterSelect,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  StatGrid,
  Text,
} from "../../components";

const colsUsage: Column<UsageRow>[] = [
  { label: "Assistant", width: "34%", render: (r) => <RichCell text={r.assistant} /> },
  { label: "Questions", width: "16%", align: "right", render: (r) => <RichCell text={r.questions} /> },
  { label: "Users", width: "16%", align: "right", render: (r) => <RichCell text={r.users} /> },
  { label: "Helpful", width: "16%", align: "right", render: (r) => <RichCell text={r.helpful} /> },
  { label: "Trend", width: "18%", align: "right", render: (r) => <RichCell text={r.trend} /> },
];

export default function MonitoringUsagePage() {
  const summary = useApiQuery(api.getUsageSummary);
  const qUsage = useApiQuery(api.listUsage);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Usage and adoption"}
              subtitle={"By department, assistant and office."}
              actions={
                <>
                  <FilterSelect label={"Period"} options={["Last 30 days", "Last 7 days", "This quarter"]} />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <Panel
              title={"Questions per day"}
              aside={
                <>
                  <Text muted>{"thousands"}</Text>
                </>
              }
            >
              <BarChart series={d.questionsPerDaySeries} />
            </Panel>
            <Columns cols={2}>
              <Panel title={"By department"}>
                <Breakdown items={d.department} />
              </Panel>
              <Panel title={"Adoption by office"}>
                <Breakdown items={d.adoptionOffice} />
              </Panel>
            </Columns>
            <DataTable query={qUsage} columns={colsUsage} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
