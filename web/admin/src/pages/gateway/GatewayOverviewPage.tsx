// AI gateway › Overview (/gateway/overview).
// Data: gateway.getOverviewSummary, gateway.exportReport.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  BarChart,
  Breakdown,
  Columns,
  Inline,
  ItemList,
  Loadable,
  PageHeader,
  Panel,
  Section,
  Split,
  StatusChip,
  Text,
} from "../../components";

export default function GatewayOverviewPage() {
  const summary = useApiQuery(api.getOverviewSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"AI gateway"}
              subtitle={
                "Every assistant and app calls one endpoint. Conduit picks the model, checks who is asking, applies budgets and records the cost."
              }
              actions={
                <>
                  <StatusChip label={"No external AI providers · locked by policy"} />
                  <ActionButton ep={api.exportReport} label={"Export report"} />
                </>
              }
            />
            <Columns cols={4}>
              <Panel>
                <Text muted>{"Requests today"}</Text>
                <Text>{"1,84,320"}</Text>
                <Text muted>{"+12% vs last Wed"}</Text>
              </Panel>
              <Panel>
                <Text muted>{"Tokens today"}</Text>
                <Text>{"212 M"}</Text>
                <Text muted>{"71% input, 29% output"}</Text>
              </Panel>
              <Panel>
                <Text muted>{"p95 latency"}</Text>
                <Text>{"1.8 s"}</Text>
                <Text muted>{"Target 3.0 s"}</Text>
              </Panel>
              <Panel>
                <Text muted>{"Errors"}</Text>
                <Text>{"0.04%"}</Text>
                <Text muted>{"38 retried, 0 failed"}</Text>
              </Panel>
            </Columns>
            <Split>
              <Section dense>
                <Panel
                  title={"Requests by hour"}
                  aside={
                    <>
                      <Text muted>{"thousands, today"}</Text>
                    </>
                  }
                >
                  <BarChart series={d.requestsHourSeries} />
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Model health"}>
                  <ItemList items={d.modelHealthItems} />
                </Panel>
              </Section>
            </Split>
            <Columns cols={2}>
              <Panel title={"Usage by department"}>
                <Text muted>{"Share of tokens"}</Text>
                <Breakdown items={d.usageDepartment} />
              </Panel>
              <Panel title={"Needs attention"}>
                <Inline>
                  <Text bold>{"Bhasha p95 above 2 s"}</Text>
                  <Text muted>{"Queue building on Pool C since 14:05. Autoscale requested a third GPU."}</Text>
                </Inline>
                <Inline>
                  <Text bold>{"Customer Care at 91% of monthly budget"}</Text>
                  <Text muted>{"Day 11 of 31. Alert sent to the department head."}</Text>
                </Inline>
                <Inline>
                  <Text bold>{"14 prompts blocked today"}</Text>
                  <Text muted>{"By Shield before routing. See the decision log."}</Text>
                </Inline>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
