// Assistant › tools (/assistant/:id/tools).
// Data: assistants.getAssistantTools, assistants.listAssistantTools, assistants.updateTool.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import { useParams } from "react-router";
import * as api from "../../api/endpoints/assistants";
import { useApiQuery } from "../../api/hooks";
import type { AssistantToolsRow } from "../../api/types/assistants";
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

export default function AssistantToolsPage() {
  const { id = "" } = useParams();
  const colsTools: Column<AssistantToolsRow>[] = [
    { label: "Tool", width: "30%", render: (r) => <RichCell text={r.tool} bold /> },
    { label: "System", width: "22%", render: (r) => <RichCell text={r.system} to={r.systemLink} /> },
    { label: "Kind", width: "14%", render: (r) => <RichCell status={r.kind} /> },
    { label: "Permission", width: "22%", render: (r) => <RichCell text={r.permission} /> },
    {
      label: "On",
      width: "12%",
      align: "right",
      render: (r) => (
        <SettingSwitch
          ep={api.updateTool}
          params={{ assistantId: id, id: r.id }}
          field="on"
          value={r.on}
          label={"On"}
        />
      ),
    },
  ];
  const summary = useApiQuery(api.getAssistantTools, { assistantId: id });
  const qTools = useApiQuery(api.listAssistantTools, { assistantId: id });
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
            <DataTable query={qTools} columns={colsTools} />
            <Inline>
              <NavButton to={"/integrations/installed"} label={"Connectors"} />
              <NavButton to={"/integrations/approvals"} label={"Approvals waiting"} />
              <NavButton to={"/agents/tools"} label={"What agents may do"} />
            </Inline>
          </>
        )}
      </Loadable>
    </Section>
  );
}
