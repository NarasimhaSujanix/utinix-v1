// Deployment › Network zone (/deployment/network).
// Data: deployment.getNetworkSummary, deployment.updateNetworkSettings, deployment.listAllowedFlows.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import type { AllowedFlowsRow } from "../../api/types/deployment";
import type { Column } from "../../components";
import {
  DataTable,
  Heading,
  ItemList,
  Loadable,
  PageHeader,
  Panel,
  RichCell,
  Section,
  SettingRow,
  SettingSwitch,
} from "../../components";

const colsAllowedFlows: Column<AllowedFlowsRow>[] = [
  { label: "From", width: "28%", render: (r) => <RichCell text={r.from} /> },
  { label: "To", width: "34%", render: (r) => <RichCell text={r.to} /> },
  { label: "Ports", width: "14%", render: (r) => <RichCell text={r.ports} code /> },
  { label: "Rule", width: "24%", render: (r) => <RichCell status={r.rule} /> },
];

export default function DeploymentNetworkPage() {
  const summary = useApiQuery(api.getNetworkSummary);
  const qAllowedFlows = useApiQuery(api.listAllowedFlows);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Network zone"}
              subtitle={
                "IT zone only. Outbound internet blocked except your internal mirror. No route to grid control systems."
              }
            />
            <Panel>
              <SettingRow
                label={"Air-gap mode"}
                note={"Disconnect from the internal mirror; updates arrive as signed offline bundles only"}
              >
                <SettingSwitch
                  ep={api.updateNetworkSettings}
                  field="airGapMode"
                  value={d.settings.airGapMode}
                  label={"Air-gap mode"}
                />
              </SettingRow>
              <ItemList items={d.items} />
            </Panel>
            <Heading>{"Allowed flows"}</Heading>
            <DataTable query={qAllowedFlows} columns={colsAllowedFlows} />
          </>
        )}
      </Loadable>
    </Section>
  );
}
