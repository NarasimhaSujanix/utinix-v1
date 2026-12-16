// Monitoring & audit › Alerts (/monitoring/alerts).
// Data: monitoring.getAlertsSummary, monitoring.listRules, monitoring.createAlertRule, monitoring.acknowledge.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import type { RulesRow } from "../../api/types/monitoring";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Heading,
  Inline,
  ItemList,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  Text,
} from "../../components";

const colsRules: Column<RulesRow>[] = [
  { label: "Rule", width: "40%", render: (r) => <RichCell text={r.rule} /> },
  { label: "Threshold", width: "25%", render: (r) => <RichCell text={r.threshold} /> },
  { label: "Notify", width: "35%", render: (r) => <RichCell text={r.notify} /> },
];

export default function MonitoringAlertsPage() {
  const summary = useApiQuery(api.getAlertsSummary);
  const qRules = useApiQuery(api.listRules);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Alerts"}
              subtitle={"Early warnings on GPUs, budgets, connectors, drift and failures."}
              actions={
                <>
                  <ActionButton ep={api.createAlertRule} label={"New alert rule"} />
                </>
              }
            />
            <Panel>
              <Inline>
                <Text bold>{"Pool C queue above threshold"}</Text>
                <Text muted>{"Bhasha speech p95 2.6 s (target 2.0 s). Autoscale requested a GPU."}</Text>
              </Inline>
              <Text muted>{"14:05"}</Text>
              <ItemList items={d.items} />
              <ActionButton ep={api.acknowledge} label={"Acknowledge"} />
            </Panel>
            <Panel>
              <Inline>
                <Text bold>{"Customer Care at 91% of monthly budget"}</Text>
                <Text muted>{"Day 11 of 31. Department head notified."}</Text>
              </Inline>
              <Text muted>{"13:40"}</Text>
              <ItemList items={d.items2} />
              <ActionButton ep={api.acknowledge} label={"Acknowledge"} />
            </Panel>
            <Panel>
              <Inline>
                <Text bold>{"SAP IS-U token expired"}</Text>
                <Text muted>{"Bill Explainer lookups failing over to “not available”."}</Text>
              </Inline>
              <Text muted>{"09:12"}</Text>
              <ItemList items={d.items3} />
            </Panel>
            <Panel>
              <Inline>
                <Text bold>{"Groundedness retries up 18% on Regulatory Library"}</Text>
                <Text muted>{"Likely cause: new circulars not yet indexed."}</Text>
              </Inline>
              <Text muted>{"Yesterday"}</Text>
              <ItemList items={d.items4} />
              <ActionButton ep={api.acknowledge} label={"Acknowledge"} />
            </Panel>
            <Panel>
              <Inline>
                <Text bold>{"Drift check passed for Reason v2.3"}</Text>
                <Text muted>{"Weekly regression run: no change beyond tolerance."}</Text>
              </Inline>
              <Text muted>{"Dec 9"}</Text>
              <ItemList items={d.items5} />
            </Panel>
            <Heading>{"Rules"}</Heading>
            <DataTable query={qRules} columns={colsRules} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
