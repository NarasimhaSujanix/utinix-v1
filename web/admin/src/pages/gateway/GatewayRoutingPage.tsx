// AI gateway › Models & routing (/gateway/routing).
// Data: gateway.getRoutingSummary, gateway.updateRoutingSettings, gateway.listRouting, gateway.createRoute, gateway.editRouting.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/gateway";
import { useApiQuery } from "../../api/hooks";
import type { RoutingRow } from "../../api/types/gateway";
import type { Column } from "../../components";
import {
  ActionButton,
  DataTable,
  Inline,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingRow,
  SettingSwitch,
} from "../../components";

const colsRouting: Column<RoutingRow>[] = [
  { label: "Route", width: "16%", render: (r) => <RichCell text={r.route} code /> },
  { label: "Primary model", width: "18%", render: (r) => <RichCell text={r.primaryModel} bold /> },
  { label: "Fallback", width: "18%", render: (r) => <RichCell text={r.fallback} /> },
  { label: "Used for", width: "28%", render: (r) => <RichCell note={r.used} /> },
  { label: "Traffic", width: "10%", align: "right", render: (r) => <RichCell text={r.traffic} /> },
  {
    label: "",
    width: "10%",
    align: "right",
    render: (r) => (
      <Inline>
        <ActionButton ep={api.editRouting} params={{ id: r.id }} label={"Edit"} />
      </Inline>
    ),
  },
];

export default function GatewayRoutingPage() {
  const summary = useApiQuery(api.getRoutingSummary);
  const qRouting = useApiQuery(api.listRouting);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Models & routing"}
              subtitle={"Apps ask for a route, not a model. Change the model behind a route without touching any app."}
              actions={
                <>
                  <ActionButton ep={api.createRoute} label={"New route"} variant="primary" />
                </>
              }
            />
            <DataTable query={qRouting} columns={colsRouting} />
            <Panel title={"Routing rules"}>
              <SettingRow label={"Fall back to Swift when Reason queue is long"} note={"When p95 wait exceeds 20 s"}>
                <SettingSwitch
                  ep={api.updateRoutingSettings}
                  field="fallBackSwiftWhen"
                  value={d.settings.fallBackSwiftWhen}
                  label={"Fall back to Swift when Reason queue is long"}
                />
              </SettingRow>
              <SettingRow label={"Retry on server error"} note={"Up to 2 times, then fall back"}>
                <SettingSwitch
                  ep={api.updateRoutingSettings}
                  field="retryServerError"
                  value={d.settings.retryServerError}
                  label={"Retry on server error"}
                />
              </SettingRow>
              <SettingRow label={"Route long documents to the long-context profile"} note={"Above 60K tokens"}>
                <SettingSwitch
                  ep={api.updateRoutingSettings}
                  field="routeLongDocumentsLong"
                  value={d.settings.routeLongDocumentsLong}
                  label={"Route long documents to the long-context profile"}
                />
              </SettingRow>
              <SettingRow
                label={"Cache identical questions for 10 minutes"}
                note={"Within the same permission scope only"}
              >
                <SettingSwitch
                  ep={api.updateRoutingSettings}
                  field="cacheIdenticalQuestions10"
                  value={d.settings.cacheIdenticalQuestions10}
                  label={"Cache identical questions for 10 minutes"}
                />
              </SettingRow>
            </Panel>
          </>
        )}
      </Loadable>
    </Section>
  );
}
