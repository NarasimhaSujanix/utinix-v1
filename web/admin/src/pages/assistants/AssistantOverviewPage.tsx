// Assistant › overview (/assistant/:id).
// Data: assistants.getAssistantOverview, assistants.saveDraft, assistants.changeOwner.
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
  KeyValues,
  Loadable,
  NavButton,
  NavLink,
  PageHeader,
  PageTabs,
  Panel,
  SearchBox,
  Section,
  StatGrid,
  Tags,
  Text,
} from "../../components";

export default function AssistantOverviewPage() {
  const { id = "" } = useParams();
  const summary = useApiQuery(api.getAssistantOverview, { assistantId: id });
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
            <StatGrid stats={d.stats} />
            <Columns cols={2}>
              <Panel title={"Configuration"}>
                <KeyValues items={d.configurationDetails} />
              </Panel>
              <Panel title={"Instructions"}>
                <SearchBox placeholder={"Assistant instructions"} />
                <ActionButton ep={api.saveDraft} params={{ assistantId: id }} label={"Save draft"} variant="primary" />
              </Panel>
            </Columns>
            <Columns cols={2}>
              <Panel title={"Used by agents"}>
                <NavLink to={"/agent/ag1"}>{"Arrears follow-upActive"}</NavLink>
                <NavLink to={"/agent/ag2"}>{"Exception queue triageActive"}</NavLink>
                <NavLink to={"/agent/ag3"}>{"Zero-consumption checkActive"}</NavLink>
                <NavLink to={"/agent/ag4"}>{"Monthly MIS packActive"}</NavLink>
                <NavLink to={"/agent/ag12"}>{"Disconnection list builderBlocked"}</NavLink>
                <NavButton to={`/agents/${id}istry`} label={"Agent registry"} />
              </Panel>
              <Panel title={"Watch it"}>
                <NavLink to={"/monitoring/usage"}>{"Usage and cost"}</NavLink>
                <NavLink to={"/monitoring/feedback"}>{"Feedback from staff"}</NavLink>
                <NavLink to={"/guardrails/decisions"}>{"Guardrail decisions"}</NavLink>
                <NavLink to={"/quality/runs"}>{"Test runs"}</NavLink>
                <NavLink to={"/monitoring/audit"}>{"Audit log"}</NavLink>
              </Panel>
            </Columns>
            <Columns cols={2}>
              <Panel
                title={"Owner"}
                aside={
                  <>
                    <ActionButton ep={api.changeOwner} params={{ assistantId: id }} label={"Change owner"} />
                  </>
                }
              >
                <ItemList items={d.ownerItems} />
                <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
                <NavLink to={"/assistants/owners"}>{"What owners can change"}</NavLink>
              </Panel>
              <Panel title={"Recent owner changes"}>
                <ItemList items={d.recentOwnerChangesItems} />
                <NavLink to={"/assistants/owners"}>{"All owner changes"}</NavLink>
              </Panel>
            </Columns>
          </>
        )}
      </Loadable>
    </Section>
  );
}
