// Settings › Admin API & webhooks (/settings/api).
// Data: settings.getApiSummary, settings.listApi, settings.addWebhook.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/settings";
import { useApiQuery } from "../../api/hooks";
import type { ApiRow } from "../../api/types/settings";
import type { Column } from "../../components";
import {
  ActionButton,
  CodeBlock,
  DataTable,
  KeyValues,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
} from "../../components";

const colsApi: Column<ApiRow>[] = [
  { label: "Webhook", width: "34%", render: (r) => <RichCell text={r.webhook} code /> },
  { label: "Events", width: "40%", render: (r) => <RichCell text={r.events} /> },
  { label: "Status", width: "26%", render: (r) => <RichCell status={r.status} /> },
];

export default function SettingsApiPage() {
  const summary = useApiQuery(api.getApiSummary);
  const qApi = useApiQuery(api.listApi);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Admin API and webhooks"}
              subtitle={"Automate admin tasks and send events to your own systems."}
            />
            <Panel title={"Admin API"}>
              <CodeBlock>
                {
                  "GET  /admin/v1/users?status=active\nPOST /admin/v1/assistants/{id}/promote\nGET  /admin/v1/audit?from=2026-12-01"
                }
              </CodeBlock>
              <KeyValues items={d.adminApiDetails} />
            </Panel>
            <DataTable query={qApi} columns={colsApi} />
            <ActionButton ep={api.addWebhook} label={"Add webhook"} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
