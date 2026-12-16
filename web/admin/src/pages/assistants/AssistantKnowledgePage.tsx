// Assistant › knowledge (/assistant/:id/knowledge).
// Data: assistants.getAssistantKnowledge, assistants.listAssistantKnowledge, assistants.updateKnowledge.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import type { AssistantKnowledgeRow } from "../../api/types/assistants";
import type { Column } from "../../components";
import {
  Crumbs,
  DataTable,
  Inline,
  Loadable,
  NavButton,
  PageHeader,
  PageTabs,
  RichCell,
  Section,
  SettingSwitch,
  Tags,
  Text,
} from "../../components";

export default function AssistantKnowledgePage() {
  const { id = "" } = useParams();
  const colsKnowledge: Column<AssistantKnowledgeRow>[] = [
    { label: "Collection", width: "34%", render: (r) => <RichCell text={r.collection} to={r.collectionLink} /> },
    { label: "Documents", width: "14%", align: "right", render: (r) => <RichCell text={r.documents} /> },
    { label: "Owner", width: "22%", render: (r) => <RichCell text={r.owner} person={r.owner} to={r.ownerLink} /> },
    { label: "Verified current", width: "14%", align: "right", render: (r) => <RichCell text={r.verifiedCurrent} /> },
    {
      label: "Use",
      width: "16%",
      align: "right",
      render: (r) => (
        <SettingSwitch
          ep={api.updateKnowledge}
          params={{ assistantId: id, id: r.id }}
          field="use"
          value={r.use}
          label={"Use"}
        />
      ),
    },
  ];
  const summary = useApiQuery(api.getAssistantKnowledge, { assistantId: id });
  const qKnowledge = useApiQuery(api.listAssistantKnowledge, { assistantId: id });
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
            <Inline>{d.text ? <Text muted>{d.text}</Text> : null}</Inline>
            <DataTable query={qKnowledge} columns={colsKnowledge} />
            <Inline>
              <NavButton to={"/knowledge/collections"} label={"All collections"} />
              <NavButton to={"/knowledge/new"} label={"New collection"} />
              <NavButton to={"/knowledge/retrieval"} label={"Test retrieval"} />
            </Inline>
          </>
        )}
      </Loadable>
    </Section>
  );
}
