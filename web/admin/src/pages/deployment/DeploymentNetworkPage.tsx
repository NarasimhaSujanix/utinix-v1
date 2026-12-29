// Deployment › Network zone (/deployment/network): IT zone only, no route to grid control systems.
// View only: the infrastructure team changes the network and air-gap mode on the servers.
// Data: deployment.getNetwork.
import * as api from "../../api/endpoints/deployment";
import { useApiQuery } from "../../api/hooks";
import { DeploymentViewOnly, Heading, Loadable, PageHeader, Panel, RowTable, Section, SettingRow, StatusChip } from "../../components";

export default function DeploymentNetworkPage() {
  const q = useApiQuery(api.getNetwork);
  return (
    <Section>
      <PageHeader title="Network zone" subtitle="IT zone only. Outbound internet blocked except your internal mirror. No route to grid control systems." />
      <Loadable query={q}>
        {(d) => (
          <>
            <DeploymentViewOnly />
            <Panel outlined>
              <SettingRow label="Air-gap mode" note={d.airGap === "On" ? "On · updates arrive only as signed offline bundles" : "Off · updates come from your internal mirror. When on, updates arrive only as signed offline bundles"}>
                <StatusChip label={d.airGap} tone={d.airGap === "On" ? "ok" : "mut"} />
              </SettingRow>
              <SettingRow label="Outbound internet" note="Blocked at the firewall"><StatusChip label="Blocked" tone="err" /></SettingRow>
              <SettingRow label="Route to OT zone (SCADA, ADMS, substations)" note="None. Verified by network scan Dec 1"><StatusChip label="No route" tone="ok" /></SettingRow>
            </Panel>
            <Heading>Allowed flows</Heading>
            <RowTable
              rows={d.flows}
              columns={[
                { label: "From", width: "28%", render: (f) => f.from },
                { label: "To", width: "34%", render: (f) => f.to },
                { label: "Ports", width: "14%", render: (f) => <code style={{ fontSize: 13 }}>{f.ports}</code> },
                { label: "Rule", width: "24%", render: (f) => <StatusChip label={f.rule} /> },
              ]}
            />
          </>
        )}
      </Loadable>
    </Section>
  );
}
