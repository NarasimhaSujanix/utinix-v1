// Workflow › builder (/workflow/:id/builder).
// Data: workflows.getWorkflowBuilder, workflows.testRun2, workflows.publish2.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/workflows";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Crumbs,
  Inline,
  ItemList,
  Loadable,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  Tags,
  Text,
} from "../../components";

export default function WorkflowBuilderPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getWorkflowBuilder, { workflowId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Workflows", to: "/workflows/all" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={<>{d.badges ? <Tags items={d.badges} /> : null}</>}
            />
            <PageTabs tabs={[]} />
            <Inline>
              <Text muted>{"12 steps · editing a draft of v5; v4 keeps running"}</Text>
              <ActionButton ep={api.testRun2} params={{ workflowId: id }} label={"Test run"} />
              <ActionButton ep={api.publish2} params={{ workflowId: id }} label={"Publish"} variant="primary" />
            </Inline>
            <ItemList items={d.items} />
            <Panel title={"Pick a step"}>
              <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
              <Inline>
                <Text bold>{"AI step"}</Text>
                <Text muted>
                  {"Extract, classify, check or draft with an assistant. Guardrails check input and output."}
                </Text>
              </Inline>
              <Inline>
                <Text bold>{"Run an agent"}</Text>
                <Text muted>{"Hand a multi-step job to a governed agent, inside its limits."}</Text>
              </Inline>
              <Inline>
                <Text bold>{"System action"}</Text>
                <Text muted>{"Read or change a connected system, as the starter or a service identity."}</Text>
              </Inline>
              <Inline>
                <Text bold>{"Approval"}</Text>
                <Text muted>{"An officer approves, sends back or rejects. Chosen by designation."}</Text>
              </Inline>
              <Inline>
                <Text bold>{"Task for a person"}</Text>
                <Text muted>{"Someone does work or fills in a form, with a deadline."}</Text>
              </Inline>
              <Inline>
                <Text bold>{"Condition"}</Text>
                <Text muted>{"Split the path on a value from an earlier step."}</Text>
              </Inline>
              <Inline>
                <Text bold>{"Wait or deadline"}</Text>
                <Text muted>{"Pause for a time, a date or an event. Escalate when a deadline passes."}</Text>
              </Inline>
              <Inline>
                <Text bold>{"Notify"}</Text>
                <Text muted>{"SMS, email, Teams, workspace or e-Office message."}</Text>
              </Inline>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
