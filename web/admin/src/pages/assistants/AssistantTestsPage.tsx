// Assistant › tests (/assistant/:id/tests).
// Data: assistants.getAssistantTests, assistants.runTestsNow.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import {
  ActionButton,
  Columns,
  Crumbs,
  Inline,
  ItemList,
  Loadable,
  NavButton,
  NavLink,
  PageHeader,
  PageTabs,
  Panel,
  Section,
  StatusChip,
  Tags,
  Text,
} from "../../components";

export default function AssistantTestsPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getAssistantTests, { assistantId: id });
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
            <Panel
              title={"Scorecard · Tender and Bid Assistant v2"}
              aside={<>{d.scorecardTenderBidAssistant ? <StatusChip label={d.scorecardTenderBidAssistant} /> : null}</>}
            >
              <Inline>{d.text ? <Text>{d.text}</Text> : null}</Inline>
              <Columns cols={2}>
                <Section dense>
                  <Inline>{d.text2 ? <Text>{d.text2}</Text> : null}</Inline>
                  <ItemList items={d.scorecardTenderBidAssistant2} />
                  <Inline>{d.text3 ? <Text muted>{d.text3}</Text> : null}</Inline>
                </Section>
                <Section dense>
                  <Inline>{d.text4 ? <Text>{d.text4}</Text> : null}</Inline>
                  <ItemList items={d.scorecardTenderBidAssistant3} />
                  <Inline>{d.text5 ? <Text muted>{d.text5}</Text> : null}</Inline>
                </Section>
                <Section dense>
                  <Inline>{d.text6 ? <Text>{d.text6}</Text> : null}</Inline>
                  <ItemList items={d.scorecardTenderBidAssistant4} />
                  <Inline>{d.text7 ? <Text muted>{d.text7}</Text> : null}</Inline>
                </Section>
                <Section dense>
                  <Inline>{d.text8 ? <Text>{d.text8}</Text> : null}</Inline>
                  <ItemList items={d.scorecardTenderBidAssistant5} />
                  <Inline>{d.text9 ? <Text muted>{d.text9}</Text> : null}</Inline>
                </Section>
                <Section dense>
                  <Inline>{d.text10 ? <Text>{d.text10}</Text> : null}</Inline>
                  <ItemList items={d.scorecardTenderBidAssistant6} />
                  <Inline>{d.text11 ? <Text muted>{d.text11}</Text> : null}</Inline>
                </Section>
                <Inline>{d.text12 ? <Text>{d.text12}</Text> : null}</Inline>
                <Inline>{d.text13 ? <Text>{d.text13}</Text> : null}</Inline>
              </Columns>
              <Inline>
                <Text muted>{"Run on Dec 10 ·"}</Text>
                <NavLink to={"/quality/testsets"}>{"approved test set"}</NavLink>
                <Text muted>{"· signed off by"}</Text>
                <NavLink to={"/user/u8"}>{"Vikram Rao"}</NavLink>
              </Inline>
            </Panel>
            <Inline>
              <ActionButton
                ep={api.runTestsNow}
                params={{ assistantId: id }}
                label={"Run tests now"}
                variant="primary"
              />
              <NavButton to={"/quality/testsets"} label={"Test sets"} />
              <NavButton to={"/quality/runs"} label={"All runs"} />
              <NavButton to={"/quality/gates"} label={"Release gates"} />
              <NavButton to={"/quality/playground"} label={"Playground"} />
            </Inline>
          </>
        )}
      </Loadable>
    </Section>
  );
}
