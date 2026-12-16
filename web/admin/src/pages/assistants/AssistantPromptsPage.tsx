// Assistant › prompts (/assistant/:id/prompts).
// Data: assistants.getAssistantPrompts, assistants.listAssistantPrompts, assistants.testPromotePrompt, assistants.rollBackPrompt.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import type { AssistantPromptsRow } from "../../api/types/assistants";
import type { Column } from "../../components";
import {
  ActionButton,
  CodeBlock,
  Crumbs,
  DataTable,
  Inline,
  Loadable,
  NavLink,
  PageHeader,
  PageTabs,
  Panel,
  RichCell,
  Section,
  Tags,
  Text,
} from "../../components";

export default function AssistantPromptsPage() {
  const { id = "" } = useParams();
  const colsPrompts: Column<AssistantPromptsRow>[] = [
    { label: "Version", width: "14%", render: (r) => <RichCell text={r.version} code /> },
    { label: "Label", width: "14%", render: (r) => <RichCell status={r.label} /> },
    { label: "Author", width: "16%", render: (r) => <RichCell text={r.author} person={r.author} /> },
    { label: "Date", width: "10%", render: (r) => <RichCell text={r.date} /> },
    { label: "Change", width: "30%", render: (r) => <RichCell text={r.change} /> },
    { label: "Test score", width: "8%", align: "right", render: (r) => <RichCell text={r.testScore} /> },
    {
      label: "",
      width: "8%",
      align: "right",
      render: (r) => (
        <Inline>
          <ActionButton
            ep={api.testPromotePrompt}
            params={{ assistantId: id, id: r.id }}
            label={"Test & promote"}
            variant="primary"
          />
          <ActionButton ep={api.rollBackPrompt} params={{ assistantId: id, id: r.id }} label={"Roll back"} />
        </Inline>
      ),
    },
  ];
  const summary = useApiQuery(api.getAssistantPrompts, { assistantId: id });
  const qPrompts = useApiQuery(api.listAssistantPrompts, { assistantId: id });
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
            <DataTable query={qPrompts} columns={colsPrompts} />
            <Panel title={"Compare v12 → v13-draft"}>
              <CodeBlock>
                {
                  "You are the HR Policy Assistant. Answer only from the passages provided.\nAsk whether the employee is regular, contract or apprentice before answering leave questions.\nCite the clause and page for every fact."
                }
              </CodeBlock>
              <Inline>
                <Text muted>
                  {"Owners edit instructions from the workspace; drafts are tested before they go live."}
                </Text>
                <NavLink to={"/assistants/owners"}>{"Owner changes"}</NavLink>
              </Inline>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
