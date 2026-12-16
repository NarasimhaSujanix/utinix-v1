// Assistant › guardrails (/assistant/:id/guardrails).
// Data: assistants.getAssistantGuardrails.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import {
  Columns,
  Crumbs,
  Heading,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  Tags,
  Text,
} from "../../components";

export default function AssistantGuardrailsPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getAssistantGuardrails, { assistantId: id });
  return (
    <Section>
      <Crumbs items={[{ label: "Assistants", to: "/assistants" }]} />
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={d.title ?? ""}
              subtitle={d.subtitle}
              actions={<>{d.badges ? <Tags items={d.badges} /> : null}</>}
            />
            <PageTabs
              tabs={[
                { label: "Overview", to: `/assistant/${id}/overview` },
                { label: "Prompt versions", to: `/assistant/${id}/prompts` },
                { label: "Knowledge", to: `/assistant/${id}/knowledge` },
                { label: "Tools", to: `/assistant/${id}/tools` },
                { label: "Guardrails", to: `/assistant/${id}/guardrails` },
                { label: "Tests", to: `/assistant/${id}/tests` },
                { label: "Rollout", to: `/assistant/${id}/rollout` },
              ]}
            />
            <Columns cols={2}>
              <Panel title={"Checks applied"}>
                <ItemList items={d.checksAppliedItems} />
                <NavButton to={"/guardrails/checks"} label={"Change checks"} />
              </Panel>
              <Panel title={"Topic rail"}>
                <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
                <Inline>{d.text2 ? <Text muted>{d.text2}</Text> : null}</Inline>
                <NavButton to={"/guardrails/topics"} label={"Edit topic rails"} />
                <Heading level={3}>{"Policy file"}</Heading>
                <NavButton to={"/guardrails/policies"} label={"Open policy"} />
                <Heading level={3}>{"What it blocked"}</Heading>
                <NavButton to={"/guardrails/decisions"} label={"Guardrail decisions"} />
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
