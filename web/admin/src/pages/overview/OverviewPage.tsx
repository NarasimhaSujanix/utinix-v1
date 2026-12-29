// Overview › overview (/).
// Data: overview.getOverviewSummary.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/overview";
import { useApiQuery } from "../../api/hooks";
import {
  BarChart,
  Breakdown,
  Columns,
  Divider,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  NavLink,
  NoticeBanner,
  PageHeader,
  Panel,
  Pipeline,
  Section,
  Split,
  StatGrid,
  Text,
} from "../../components";

export default function OverviewPage() {
  const summary = useApiQuery(api.getOverviewSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Good afternoon, Arjun"}
              subtitle={"Everything running on the Utinix platform today · Production · primary data centre, India"}
              actions={
                <>
                  <NavButton to={"/monitoring/value"} label={"Value report"} icon="sparkle" />
                  <NavButton to={"/access/users"} label={"Invite users"} variant="primary" />
                </>
              }
            />
            <StatGrid stats={d.stats} />
            <Panel
              outlined
              title={"Every request, today"}
              aside={
                <>
                  <Text muted>{"Each question passes the same path inside your network"}</Text>
                </>
              }
            >
              <Pipeline steps={d.pipeline} />
              <ItemList items={d.everyRequestTodayItems} />
            </Panel>
            <Split>
              <Section dense>
                <Panel
                  title={"Questions per day"}
                  aside={
                    <>
                      <Text muted>{"thousands, last 30 days"}</Text>
                    </>
                  }
                >
                  <BarChart series={d.questionsPerDaySeries} />
                </Panel>
              </Section>
              <Section dense>
                <Panel
                  outlined
                  title={"Needs attention"}
                  aside={
                    <>
                      <NavLink to={"/monitoring/alerts"}>{"All alerts"}</NavLink>
                    </>
                  }
                >
                  <Inline>
                    <Text bold>{"Pool C queue above threshold"}</Text>
                    <Text muted>{"Bhasha speech p95 2.6 s (target 2.0 s). Autoscale requested a GPU."}</Text>
                  </Inline>
                  <Inline>
                    <Text bold>{"Customer Care at 91% of monthly budget"}</Text>
                    <Text muted>{"Day 11 of 31. Department head notified."}</Text>
                  </Inline>
                  <Inline>
                    <Text bold>{"SAP IS-U token expired"}</Text>
                    <Text muted>{"Bill Explainer lookups failing over to “not available”."}</Text>
                  </Inline>
                  <Inline>
                    <Text bold>{"Groundedness retries up 18% on Regulatory Library"}</Text>
                    <Text muted>{"Likely cause: new circulars not yet indexed."}</Text>
                  </Inline>
                  <Divider />
                  <NavLink to={"/integrations/approvals"}>{"4 actions waiting for approval"}</NavLink>
                  <NavLink to={"/access/reviews"}>{"Q4 access review 64% complete"}</NavLink>
                </Panel>
              </Section>
            </Split>
            <Columns cols={3}>
              <Panel title={"Assistants"} to={"/assistants"}>
                <Inline>
                  <Text bold>{"8"}</Text>
                  <Text muted>{"Live"}</Text>
                  <Text bold>{"4"}</Text>
                  <Text muted>{"Pilot"}</Text>
                  <Text bold>{"5"}</Text>
                  <Text muted>{"Testing"}</Text>
                </Inline>
              </Panel>
              <Panel title={"Budgets this month"} to={"/gateway/budgets"}>
                <Breakdown items={d.budgetsMonth} />
              </Panel>
              <Panel title={"GPU pools"} to={"/models/serving"}>
                <Breakdown items={d.gpuPools} />
              </Panel>
            </Columns>
            <NoticeBanner
              notice={d.notice}
              actions={
                <>
                  <NavButton to={"/guardrails/maturity"} label={"See the path to Level 4"} variant="primary" />
                </>
              }
            />
          </>
        )}
      </Loadable>
    </Section>
  );
}
