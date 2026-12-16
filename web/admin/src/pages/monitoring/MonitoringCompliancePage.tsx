// Monitoring & audit › Compliance evidence (/monitoring/compliance).
// Data: monitoring.getComplianceSummary, monitoring.downloadEvidencePack.
// Generated from the utinix-admin mockup; edit freely, it is not regenerated.
import * as api from "../../api/endpoints/monitoring";
import { useApiQuery } from "../../api/hooks";
import { ActionButton, Columns, ItemList, Loadable, PageHeader, Panel, Section, Text } from "../../components";

export default function MonitoringCompliancePage() {
  const summary = useApiQuery(api.getComplianceSummary);
  return (
    <Section>
      <Loadable query={summary}>
        {(d) => (
          <>
            <PageHeader
              title={"Compliance evidence"}
              subtitle={
                "Architecture, controls and evidence mapped to the guidelines your IT and audit teams already use."
              }
              actions={
                <>
                  <ActionButton ep={api.downloadEvidencePack} label={"Download evidence pack"} variant="primary" />
                </>
              }
            />
            <Columns cols={2}>
              <Panel>
                <ItemList items={d.items} />
                <Text>{"Evidence"}</Text>
                <Text>{"IT/OT separation evidence"}</Text>
                <Text>{"Provenance register for models and packages"}</Text>
                <Text>{"Pre-deployment test results"}</Text>
              </Panel>
              <Panel>
                <ItemList items={d.items2} />
                <Text>{"Evidence"}</Text>
                <Text>{"Purpose register per assistant"}</Text>
                <Text>{"Masking rules and test results"}</Text>
                <Text>{"Retention settings"}</Text>
              </Panel>
              <Panel>
                <ItemList items={d.items3} />
                <Text>{"Evidence"}</Text>
                <Text>{"180-day log retention in India"}</Text>
                <Text>{"NTP sync to NIC/NPL"}</Text>
                <Text>{"Incident runbook"}</Text>
              </Panel>
              <Panel>
                <ItemList items={d.items4} />
                <Text>{"Evidence"}</Text>
                <Text>{"Model register"}</Text>
                <Text>{"Risk assessments per assistant"}</Text>
                <Text>{"Policy files and approvals"}</Text>
              </Panel>
            </Columns>
            <Text muted>{"DPDP obligations apply from May 2027; controls are in place ahead of that date."}</Text>
          </>
        )}
      </Loadable>
    </Section>
  );
}
