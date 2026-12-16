// Workflow run › overview (/wfrun/:id).
// Data: workflows.getWfrunOverview.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import {
  Crumbs,
  Inline,
  ItemList,
  Loadable,
  NavLink,
  PageHeader,
  Panel,
  Section,
  Split,
  StatGrid,
  Text,
} from "../../components";

export default function WfrunOverviewPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getWfrunOverview, { runId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Workflows", to: "/workflows/runs" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader title={d.title ?? ""} subtitle={d.subtitle} />
            <StatGrid stats={d.stats} />
            <Split>
              <Section dense>
                <Panel>
                  <Inline>{d.text ? <Text>{d.text}</Text> : null}</Inline>
                  <Inline>
                    <Text bold>{"Read the application and documents"}</Text>
                    <Text muted>
                      {
                        "AI step Applicant, load (kW), category, address, ID proof, ownership proof · confidence 93% · guardrails pass ·"
                      }
                    </Text>
                    <NavLink to={"/monitoring/traces"}>{"trace"}</NavLink>
                  </Inline>
                  <Inline>
                    <Text bold>{"Check documents against the checklist"}</Text>
                    <Text muted>{"AI step Missing documents with clause · confidence 94% · guardrails pass ·"}</Text>
                    <NavLink to={"/monitoring/traces"}>{"trace"}</NavLink>
                  </Inline>
                  <Inline>{d.text2 ? <Text>{d.text2}</Text> : null}</Inline>
                  <Inline>{d.text3 ? <Text>{d.text3}</Text> : null}</Inline>
                  <Inline>
                    <Text bold>{"Draft the cost estimate"}</Text>
                    <Text muted>
                      {"AI step Estimate from the schedule of charges · confidence 97% · guardrails pass ·"}
                    </Text>
                    <NavLink to={"/monitoring/traces"}>{"trace"}</NavLink>
                  </Inline>
                  <Inline>{d.text4 ? <Text>{d.text4}</Text> : null}</Inline>
                  <Inline>{d.text5 ? <Text>{d.text5}</Text> : null}</Inline>
                  <Inline>{d.text6 ? <Text>{d.text6}</Text> : null}</Inline>
                </Panel>
              </Section>
              <Section dense>
                <Panel title={"Status"}>
                  <ItemList items={d.statusItems} />
                  <Inline>{d.text7 ? <Text>{d.text7}</Text> : null}</Inline>
                </Panel>
                <Panel title={"Records"}>
                  <NavLink to={"/monitoring/audit"}>{"Audit log for this run"}</NavLink>
                  <NavLink to={"/monitoring/traces"}>{"AI traces"}</NavLink>
                </Panel>
              </Section>
            </Split>
          </>
        )}
      </Loadable>
    </Section>
  );
}
